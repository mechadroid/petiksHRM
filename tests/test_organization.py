import datetime as dt

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection
from django.db.models import ProtectedError
from django.test import Client as Browser
from django.utils import timezone
from django_tenants.utils import schema_context

from core.accounts.models import User
from core.organization import models as m
from core.organization import services

pytestmark = pytest.mark.django_db(transaction=True)
PASSWORD = "a-long-test-password-42"
HIRED = dt.date(2025, 1, 6)


@pytest.fixture
def acme(two_clients):
    with schema_context("acme"):
        yield


def person(first, **extra):
    return services.create_employee(
        first_name=first, last_name="Cruz", hire_date=HIRED,
        employment_type=m.EmploymentType.objects.get(name="Probationary"), **extra)


def org():
    company = m.Company.objects.create(name="Acme Health")
    branch = m.Branch.objects.create(company=company, name="Main")
    dept = m.Department.objects.create(company=company, name="Nursing")
    title = m.JobTitle.objects.create(name="Nurse")
    boss = m.Position.objects.create(name="Charge Nurse", job_title=title, department=dept, branch=branch)
    staff = m.Position.objects.create(name="Staff Nurse", job_title=title, department=dept,
                                      branch=branch, reports_to=boss)
    return boss, staff


def assign(employee, position, **extra):
    extra.setdefault("is_home", True)
    extra.setdefault("start_date", HIRED)
    item = m.EmployeeAssignment(employee=employee, position=position, **extra)
    item.full_clean()
    item.save()
    return item


def test_numbers_are_generated_and_skip_ones_typed_by_hr(acme):
    assert person("A").employee_number == "EMP-00001"
    person("B", employee_number="EMP-00002")
    assert person("C").employee_number == "EMP-00003"
    with pytest.raises(ValidationError):
        person("D", employee_number="emp-00001")


def test_employees_and_their_references_cannot_be_deleted(acme):
    user = User.objects.create_user("nurse1", PASSWORD)
    employee = person("A", user=user)
    with pytest.raises(ValidationError):
        employee.delete()
    with pytest.raises(ProtectedError):
        m.Employee.objects.filter(pk=employee.pk).delete()
    with pytest.raises(ProtectedError):
        user.delete()


def test_database_itself_refuses_to_orphan_history(acme):
    employee = person("A")
    with pytest.raises(IntegrityError):
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM organization_employee WHERE id = %s", [employee.pk])


def test_history_answers_what_someone_was_on_a_date(acme):
    employee = person("A")
    regular = m.EmploymentType.objects.get(name="Regular")
    services.change_employment(employee, employment_type=regular, effective_date=dt.date(2025, 7, 6))
    assert services.employment_on(employee, dt.date(2025, 3, 1)).employment_type.name == "Probationary"
    assert services.employment_on(employee, dt.date(2025, 8, 1)).employment_type == regular
    with pytest.raises(ValidationError):
        services.change_employment(employee, status="suspended", effective_date=dt.date(2025, 2, 1))
    with pytest.raises(ValidationError):
        services.change_employment(employee, status="suspended",
                                   effective_date=timezone.localdate() + dt.timedelta(days=1))


def test_line_manager_follows_position_then_override(acme):
    boss_post, staff_post = org()
    boss, nurse, other = person("Boss"), person("Nurse"), person("Other")
    assert services.line_managers(nurse) == []
    assign(boss, boss_post)
    link = assign(nurse, staff_post)
    assert services.line_managers(nurse) == [boss]
    link.manager_override = other
    link.save()
    assert services.line_managers(nurse) == [other]


def test_only_one_home_assignment_at_a_time(acme):
    boss_post, staff_post = org()
    nurse = person("Nurse")
    assign(nurse, staff_post)
    assign(nurse, boss_post, is_home=False)  # secondary is fine
    with pytest.raises(ValidationError):
        assign(nurse, boss_post)


def test_reporting_loops_are_rejected(acme):
    boss_post, staff_post = org()
    boss_post.reports_to = staff_post
    with pytest.raises(ValidationError):
        boss_post.full_clean()


def test_clients_do_not_see_each_other(two_clients):
    with schema_context("acme"):
        person("A")
    with schema_context("beta"):
        assert m.Employee.objects.count() == 0
        assert m.EmploymentType.objects.count() == 6


def test_admin_screens_work_per_site(two_clients):
    for schema in ("acme", "public"):
        with schema_context(schema):
            User.objects.create_superuser("admin", PASSWORD)
    sites = {}
    for host in ("acme.localhost", "localhost"):
        sites[host] = Browser(HTTP_HOST=host)
        sites[host].post("/admin/login/?next=/admin/", {"username": "admin", "password": PASSWORD})

    client = sites["acme.localhost"]
    for name in ("company", "branch", "department", "jobtitle", "position", "employee",
                 "employeeassignment", "employmenttype", "employeenumberformat"):
        assert client.get(f"/admin/organization/{name}/").status_code == 200, name
        assert client.get(f"/admin/organization/{name}/add/").status_code == 200, name

    with schema_context("acme"):
        regular = m.EmploymentType.objects.get(name="Regular").pk
    form = {"employee_number": "", "first_name": "Ana", "last_name": "Reyes", "hire_date": "2025-01-06",
            "employment_type": regular, "status": "active",
            "history-TOTAL_FORMS": 0, "history-INITIAL_FORMS": 0,
            "assignments-TOTAL_FORMS": 0, "assignments-INITIAL_FORMS": 0}
    assert client.post("/admin/organization/employee/add/", form).status_code == 302
    with schema_context("acme"):
        ana = m.Employee.objects.get()
        assert ana.employee_number == "EMP-00001" and ana.history.count() == 1
        record = ana.history.get().pk
    form.update({"status": "suspended", "history-TOTAL_FORMS": 1, "history-INITIAL_FORMS": 1,
                 "history-0-id": record, "history-0-employee": ana.pk})
    assert client.post(f"/admin/organization/employee/{ana.pk}/change/", form).status_code == 302
    with schema_context("acme"):
        ana.refresh_from_db()
        assert ana.status == "suspended" and ana.history.count() == 2

    platform = sites["localhost"]
    assert platform.get("/admin/").status_code == 200
    assert platform.get("/admin/organization/employee/").status_code == 403


def test_assignments_can_be_managed_on_the_employee_page(two_clients):
    with schema_context("acme"):
        User.objects.create_superuser("admin", PASSWORD)
        boss_post, staff_post = org()
        regular = m.EmploymentType.objects.get(name="Regular").pk
        boss_pk, staff_pk = boss_post.pk, staff_post.pk
    browser = Browser(HTTP_HOST="acme.localhost")
    browser.post("/admin/login/?next=/admin/", {"username": "admin", "password": PASSWORD})
    form = {"employee_number": "", "first_name": "Ana", "last_name": "Reyes", "hire_date": "2025-01-06",
            "employment_type": regular, "status": "active",
            "history-TOTAL_FORMS": 0, "history-INITIAL_FORMS": 0,
            "assignments-TOTAL_FORMS": 1, "assignments-INITIAL_FORMS": 0,
            "assignments-0-position": staff_pk, "assignments-0-is_home": "on",
            "assignments-0-start_date": "2025-01-06"}
    response = browser.post("/admin/organization/employee/add/", form)
    assert response.status_code == 302, response.content.decode()[-3000:]
    with schema_context("acme"):
        ana = m.Employee.objects.get()
        first = ana.assignments.get()
        record = ana.history.get().pk
    url = f"/admin/organization/employee/{ana.pk}/change/"
    assert browser.get(url).status_code == 200

    # Transfer: close the old home assignment and add the new one in a single save.
    form.update({
        "history-TOTAL_FORMS": 1, "history-INITIAL_FORMS": 1,
        "history-0-id": record, "history-0-employee": ana.pk,
        "assignments-TOTAL_FORMS": 2, "assignments-INITIAL_FORMS": 1,
        "assignments-0-id": first.pk, "assignments-0-employee": ana.pk,
        "assignments-1-employee": ana.pk, "assignments-1-position": boss_pk,
        "assignments-1-is_home": "on", "assignments-1-start_date": "2025-06-01"})
    overlapping = browser.post(url, form)
    assert overlapping.status_code == 200 and "Home assignments overlap" in overlapping.content.decode()
    form["assignments-0-end_date"] = "2025-05-31"
    saved = browser.post(url, form)
    assert saved.status_code == 302, saved.content.decode()[-3000:]
    with schema_context("acme"):
        assert ana.assignments.count() == 2
        assert services.home_assignment(ana).position_id == boss_pk
