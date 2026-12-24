import datetime as dt

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection
from django.test import Client as Browser
from django_tenants.utils import schema_context

from core.access import services as access
from core.access.models import GrantStatus, Role, RoleGrant
from core.accounts.models import User
from core.audit.models import AuditEntry
from core.organization import models as m
from core.organization import services

pytestmark = pytest.mark.django_db(transaction=True)
PASSWORD = "a-long-test-password-42"
HIRED = dt.date(2025, 1, 6)


@pytest.fixture
def people(two_clients):
    call_command("onboard_client", schema="acme", tenant_admin="tadmin", hr_admin="hradmin", by="Tester")
    with schema_context("acme"):
        users = {n: User.objects.get(login_id=n) for n in ("tadmin", "hradmin")}
        for user in users.values():
            user.set_password(PASSWORD)
            user.must_change_password = False
            user.save()
        for name in ("officer", "third"):
            users[name] = User.objects.create_user(name, PASSWORD)
        yield users


def sign_in(name):
    browser = Browser(HTTP_HOST="acme.localhost")
    assert browser.login(username=name, password=PASSWORD)
    browser.post("/admin/login/?next=/admin/", {"username": name, "password": PASSWORD})
    return browser


def two_branches():
    company = m.Company.objects.create(name="Acme Health")
    dept = m.Department.objects.create(company=company, name="Nursing")
    title = m.JobTitle.objects.create(name="Nurse")
    result = []
    for name in ("North", "South"):
        branch = m.Branch.objects.create(company=company, name=name)
        post = m.Position.objects.create(name="Staff Nurse", job_title=title, department=dept, branch=branch)
        person = services.create_employee(
            first_name=name, last_name="Cruz", hire_date=HIRED,
            employment_type=m.EmploymentType.objects.get(name="Regular"))
        m.EmployeeAssignment.objects.create(employee=person, position=post, is_home=True, start_date=HIRED)
        result.append((branch, post, person))
    return result


def make_officer(people, branch):
    grant = access.request_grant(by=people["tadmin"], user=people["officer"],
                                 role=Role.HR_OFFICER, branches=[branch])
    access.decide_grant(by=people["hradmin"], grant=grant, approve=True)
    return grant


def test_onboarding_works_only_once(people):
    connection.set_schema_to_public()
    with pytest.raises(CommandError):
        call_command("onboard_client", schema="acme", tenant_admin="x", hr_admin="y", by="Tester")
    with schema_context("acme"):
        entry = AuditEntry.objects.filter(model="access.rolegrant").first()
        assert entry.actor is None and entry.actor_label == "platform: Tester"


def test_two_person_rule(people):
    tadmin, hradmin, third = people["tadmin"], people["hradmin"], people["third"]
    with pytest.raises(ValidationError):
        access.request_grant(by=tadmin, user=tadmin, role=Role.HR_ADMIN)
    with pytest.raises(PermissionDenied):
        access.request_grant(by=hradmin, user=third, role=Role.HR_ADMIN)
    grant = access.request_grant(by=tadmin, user=third, role=Role.HR_ADMIN)
    assert grant.status == GrantStatus.PENDING and not access.has_role(third, Role.HR_ADMIN)
    for wrong in (tadmin, third):
        with pytest.raises((PermissionDenied, ValidationError)):
            access.decide_grant(by=wrong, grant=grant, approve=True)
    access.decide_grant(by=hradmin, grant=grant, approve=True)
    assert access.has_role(third, Role.HR_ADMIN)
    third.refresh_from_db()
    assert third.is_staff
    access.revoke_grant(by=tadmin, grant=grant)
    third.refresh_from_db()
    assert not access.has_role(third, Role.HR_ADMIN) and not third.is_staff


def test_tenant_admin_sees_no_hr_data_and_cannot_become_superuser(people):
    (_, _, person), _ = two_branches()
    browser = sign_in("tadmin")
    assert browser.get("/admin/organization/employee/").status_code == 403
    assert browser.get(f"/admin/organization/employee/{person.pk}/change/").status_code == 403
    assert browser.get("/admin/accounts/user/").status_code == 200
    log = browser.get("/admin/audit/auditentry/").content.decode()
    assert "Cruz" not in log
    me = people["tadmin"]
    browser.post(f"/admin/accounts/user/{me.pk}/change/",
                 {"login_id": "tadmin", "is_active": "on", "is_superuser": "on", "is_staff": "on"})
    me.refresh_from_db()
    assert not me.is_superuser


def test_hr_officer_is_limited_to_assigned_branches(people):
    (north, north_post, ann), (south, south_post, sam) = two_branches()
    make_officer(people, north)
    browser = sign_in("officer")
    listing = browser.get("/admin/organization/employee/").content.decode()
    assert ann.employee_number in listing and sam.employee_number not in listing
    assert browser.get(f"/admin/organization/employee/{sam.pk}/change/").status_code == 302
    assert browser.get(f"/admin/organization/employee/{ann.pk}/change/").status_code == 200
    assert browser.get("/admin/organization/company/add/").status_code == 403
    assert browser.get("/admin/accounts/user/").status_code == 403

    form = {"employee_number": "", "first_name": "New", "last_name": "Hire", "hire_date": "2025-02-03",
            "employment_type": m.EmploymentType.objects.get(name="Regular").pk, "status": "active",
            "history-TOTAL_FORMS": 0, "history-INITIAL_FORMS": 0,
            "assignments-TOTAL_FORMS": 1, "assignments-INITIAL_FORMS": 0,
            "assignments-0-position": south_post.pk, "assignments-0-is_home": "on",
            "assignments-0-start_date": "2025-02-03"}
    refused = browser.post("/admin/organization/employee/add/", form)
    assert refused.status_code == 200 and "your own branches" in refused.content.decode()
    form["assignments-0-position"] = north_post.pk
    assert browser.post("/admin/organization/employee/add/", form).status_code == 302

    # Can edit someone in their own branch, but not move them to another one.
    with schema_context("acme"):
        record, link = ann.history.get().pk, ann.assignments.get().pk
    edit = dict(form, **{
        "first_name": "Anna", "history-TOTAL_FORMS": 1, "history-INITIAL_FORMS": 1,
        "history-0-id": record, "history-0-employee": ann.pk,
        "assignments-TOTAL_FORMS": 1, "assignments-INITIAL_FORMS": 1,
        "assignments-0-id": link, "assignments-0-employee": ann.pk,
        "assignments-0-position": north_post.pk, "assignments-0-start_date": "2025-01-06"})
    url = f"/admin/organization/employee/{ann.pk}/change/"
    assert browser.post(url, edit).status_code == 302
    moved = browser.post(url, dict(edit, **{"assignments-0-position": south_post.pk}))
    assert moved.status_code == 200 and "your own branches" in moved.content.decode()


def test_confirmer_sees_only_pending_items(people):
    tadmin, hradmin, third = people["tadmin"], people["hradmin"], people["third"]
    grant = access.request_grant(by=tadmin, user=third, role=Role.CONFIRMER)
    access.decide_grant(by=hradmin, grant=grant, approve=True)
    access.request_grant(by=tadmin, user=people["officer"], role=Role.HR_ADMIN)
    browser = sign_in("third")
    page = browser.get("/admin/access/rolegrant/")
    assert page.status_code == 200
    assert [g.user.login_id for g in page.context["cl"].queryset] == ["officer"]
    assert browser.get("/admin/organization/employee/").status_code == 403


def test_audit_records_changes_and_cannot_be_edited(people):
    company = m.Company.objects.create(name="Old name")
    company.name = "New name"
    company.save()
    entry = AuditEntry.objects.filter(model="organization.company", action="update").get()
    assert entry.changes == {"name": ["Old name", "New name"]}
    secret = AuditEntry.objects.filter(model="accounts.user").first()
    assert secret.changes.get("password") == "changed"
    with pytest.raises(ValidationError):
        entry.save()
    for statement in ("UPDATE audit_auditentry SET actor_label = 'x'", "DELETE FROM audit_auditentry"):
        with pytest.raises(DatabaseError), connection.cursor() as cursor:
            cursor.execute(statement)
