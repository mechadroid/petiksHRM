import datetime as dt

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, connection
from django.utils import timezone

from core.access import services as access
from core.access.models import Role
from core.accounts.models import User
from core.approvals import services as approvals
from core.approvals.models import ApprovalRequest, RequestStep, Rule, Status, Workflow
from core.organization import models as m
from core.organization import services as org

from .test_access import HIRED, PASSWORD, people, sign_in  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)
TYPE = "dummy"


@pytest.fixture
def team(people):  # noqa: F811
    """staff -> supervisor, then HR Admin."""
    company = m.Company.objects.create(name="Acme")
    branch = m.Branch.objects.create(company=company, name="Main")
    dept = m.Department.objects.create(company=company, name="Nursing")
    title = m.JobTitle.objects.create(name="Nurse")
    common = dict(job_title=title, department=dept, branch=branch)
    boss_post = m.Position.objects.create(name="Charge", **common)
    staff_post = m.Position.objects.create(name="Staff", reports_to=boss_post, **common)

    def hire(login, post):
        user = User.objects.create_user(login, PASSWORD)
        employee = org.create_employee(
            first_name=login, last_name="Cruz", hire_date=HIRED, user=user,
            employment_type=m.EmploymentType.objects.get(name="Regular"))
        link = m.EmployeeAssignment.objects.create(
            employee=employee, position=post, is_home=True, start_date=HIRED)
        return employee, link

    boss, boss_link = hire("boss", boss_post)
    staff, _ = hire("staff", staff_post)
    flow = Workflow.objects.create(request_type=TYPE, is_active=True)
    flow.steps.create(level=1, rule=Rule.LINE_MANAGER)
    flow.steps.create(level=2, rule=Rule.HR_ADMIN)
    return dict(people, boss=boss.user, staff=staff.user, me=staff, boss_link=boss_link,
                branch=branch, flow=flow)


def submit(team, source="1", **extra):
    return approvals.submit(request_type=TYPE, source_id=source, requester=team["me"], **extra)


def pending_level(request):
    return request.steps.get(round=request.round, status="pending")


def test_levels_approve_in_order(team):
    request = submit(team)
    with pytest.raises(PermissionDenied):
        approvals.act(request=request, by=team["hradmin"], decision="approve")
    with pytest.raises(PermissionDenied):
        approvals.act(request=request, by=team["staff"], decision="approve")
    approvals.act(request=request, by=team["boss"], decision="approve")
    assert pending_level(request).level == 2
    done = approvals.act(request=request, by=team["hradmin"], decision="approve")
    assert done.status == Status.APPROVED


def test_vacant_last_level_goes_to_hr_instead_of_approving(team):
    team["flow"].steps.filter(level=2).update(rule=Rule.DEPARTMENT_HEAD)  # no head set
    request = submit(team)
    approvals.act(request=request, by=team["boss"], decision="approve")
    request.refresh_from_db()
    assert request.status == Status.PENDING and pending_level(request).rule == Rule.HR_FALLBACK


def test_return_restarts_at_level_one(team):
    request = submit(team)
    approvals.act(request=request, by=team["boss"], decision="approve")
    with pytest.raises(ValidationError):
        approvals.act(request=request, by=team["hradmin"], decision="return")
    request = approvals.act(request=request, by=team["hradmin"], decision="return", reason="Fix dates")
    request = approvals.resubmit(request=request, by=team["staff"])
    assert request.round == 2 and pending_level(request).level == 1


def test_deadline_escalates_and_never_approves(team):
    request = submit(team)
    RequestStep.objects.filter(status="pending").update(due_at=timezone.now() - dt.timedelta(hours=1))
    assert approvals.process_deadlines() == 1
    request.refresh_from_db()
    assert request.status == Status.PENDING and pending_level(request).level == 2
    with pytest.raises(PermissionDenied):
        approvals.act(request=request, by=team["boss"], decision="approve")


def test_override_only_after_appeal_and_only_if_authorised(team):
    request = submit(team)
    request = approvals.act(request=request, by=team["boss"], decision="reject", reason="Short staffed")
    with pytest.raises(PermissionDenied):
        approvals.decide_appeal(request=request, by=team["hradmin"], override=True, reason="x")
    grant = access.request_grant(by=team["tadmin"], user=team["third"], role=Role.HR_ADMIN)
    access.decide_grant(by=team["hradmin"], grant=grant, approve=True)
    right = access.request_grant(by=team["tadmin"], user=team["third"], role=Role.OVERRIDE)
    access.decide_grant(by=team["hradmin"], grant=right, approve=True)
    with pytest.raises(ValidationError):  # no appeal yet
        approvals.decide_appeal(request=request, by=team["third"], override=True, reason="x")
    approvals.appeal(request=request, by=team["staff"], reason="Please review")
    done = approvals.decide_appeal(request=request, by=team["third"], override=True, reason="Cover found")
    assert done.status == Status.APPROVED
    actions = list(done.log.values_list("action", flat=True))
    assert "reject" in actions and "overridden" in actions


def test_late_appeal_is_refused(team):
    request = submit(team)
    request = approvals.act(request=request, by=team["boss"], decision="reject", reason="No")
    ApprovalRequest.objects.update(appeal_deadline=timezone.now() - dt.timedelta(minutes=1))
    with pytest.raises(ValidationError):
        approvals.appeal(request=request, by=team["staff"], reason="Late")


def test_all_mode_needs_everyone(team):
    grant = access.request_grant(by=team["tadmin"], user=team["third"], role=Role.HR_ADMIN)
    access.decide_grant(by=team["hradmin"], grant=grant, approve=True)
    team["flow"].steps.filter(level=2).update(mode="all")
    request = submit(team)
    approvals.act(request=request, by=team["boss"], decision="approve")
    request = approvals.act(request=request, by=team["hradmin"], decision="approve")
    assert request.status == Status.PENDING
    assert approvals.act(request=request, by=team["third"], decision="approve").status == Status.APPROVED


def test_failing_module_handler_undoes_the_approval(team):
    def broken(request):
        if request.status == Status.APPROVED:
            raise RuntimeError("balance update failed")

    approvals.register(TYPE, broken)
    try:
        request = submit(team)
        approvals.act(request=request, by=team["boss"], decision="approve")
        with pytest.raises(RuntimeError):
            approvals.act(request=request, by=team["hradmin"], decision="approve")
        request.refresh_from_db()
        assert request.status == Status.PENDING and pending_level(request).level == 2
    finally:
        approvals._handlers.pop(TYPE)


def test_log_is_append_only_and_screens_are_restricted(team):
    request = submit(team)
    with pytest.raises(DatabaseError), connection.cursor() as cursor:
        cursor.execute("DELETE FROM approvals_approvallog")
    hr, tenant = sign_in("hradmin"), sign_in("tadmin")
    for url in ("/admin/approvals/workflow/", f"/admin/approvals/workflow/{team['flow'].pk}/change/",
                "/admin/approvals/workflow/add/", "/admin/approvals/approvalrequest/",
                f"/admin/approvals/approvalrequest/{request.pk}/change/"):
        assert hr.get(url).status_code == 200, url
    assert tenant.get("/admin/approvals/approvalrequest/").status_code == 403
