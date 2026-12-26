"""The public interface of Approvals. Modules call these and register a handler."""
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from core.access import services as access
from core.access.models import GrantStatus, Role, RoleGrant
from core.organization import services as org
from core.organization.models import Employee

from .calendar import end_of_working_day_after
from .models import (ApprovalLog, ApprovalRequest, Mode, RequestStep, Rule, Status, StepApprover,
                     StepStatus, Workflow)

APPEAL_DAYS = 3
_handlers = {}
_summaries = {}


def register(request_type, handler):
    """handler(request) runs inside the same transaction whenever the status changes."""
    _handlers[request_type] = handler


def register_summary(request_type, function):
    """function(request) -> dict of facts an approver needs to decide."""
    _summaries[request_type] = function


def summary(request):
    function = _summaries.get(request.request_type)
    return function(request) if function else {"title": request.request_type}


def waiting_for(user):
    """This user's open turns, oldest deadline first."""
    return (StepApprover.objects.filter(
        user=user, decision="", step__status=StepStatus.PENDING,
        step__request__status=Status.PENDING)
        .select_related("step__request__requester").order_by("step__due_at"))


def _log(request, action, actor=None, step=None, reason=""):
    ApprovalLog.objects.create(request=request, action=action, actor=actor, reason=reason,
                               level=step.level if step else None)


def _set_status(request, status):
    request.status = status
    request.save()
    handler = _handlers.get(request.request_type)
    if handler:
        handler(request)  # if it fails, the whole action is rolled back


def _locked(request):
    return ApprovalRequest.objects.select_for_update().get(pk=request.pk)


def _users_with_role(role, branch_id=None):
    grants = RoleGrant.objects.filter(role=role, status=GrantStatus.ACTIVE, user__is_active=True)
    if branch_id is not None:
        grants = grants.filter(rolegrantbranch__branch_id=branch_id)
    return [g.user for g in grants.select_related("user")]


def _approvers(rule, requester):
    home = org.home_assignment(requester)
    branch = home.position.branch_id if home else None
    if rule == Rule.LINE_MANAGER:
        users = [e.user for e in org.line_managers(requester)]
    elif rule == Rule.DEPARTMENT_HEAD:
        head = home.position.department.head_position_id if home else None
        ids = org.current_assignments().filter(position_id=head).values("employee_id") if head else []
        users = [e.user for e in Employee.objects.filter(pk__in=ids, status="active")]
    elif rule == Rule.HR_ADMIN:
        users = _users_with_role(Role.HR_ADMIN)
    else:
        users = _users_with_role(Role.HR_OFFICER, branch) if branch else []
        if rule == Rule.HR_FALLBACK:
            users += _users_with_role(Role.HR_ADMIN)
    # No login or inactive counts as vacant. Nobody approves their own request.
    return list({u.pk: u for u in users if u and u.is_active and u.pk != requester.user_id}.values())


def _activate(request, step):
    now = timezone.now()
    step.status = StepStatus.PENDING
    step.due_at = end_of_working_day_after(now, step.deadline_days, request.requester)
    if request.needed_by and now < request.needed_by < step.due_at:
        step.due_at = request.needed_by
    step.save()


def _advance(request):
    """Open the next level that has someone to act. HR is the backstop."""
    steps = request.steps.filter(round=request.round)
    for step in steps.filter(status=StepStatus.WAITING).order_by("level"):
        users = _approvers(step.rule, request.requester)
        if not users:
            step.status = StepStatus.SKIPPED
            step.save()
            _log(request, "skipped", step=step, reason="No one can act at this level.")
            continue
        StepApprover.objects.bulk_create(StepApprover(step=step, user=u) for u in users)
        _activate(request, step)
        return
    last = steps.order_by("level").last()
    if last.status == StepStatus.APPROVED:
        _set_status(request, Status.APPROVED)
        return
    if last.rule == Rule.HR_FALLBACK:
        _log(request, "no_approver", step=last, reason="HR could not be assigned or has not acted.")
        return
    backstop = RequestStep.objects.create(
        request=request, round=request.round, level=last.level + 1, rule=Rule.HR_FALLBACK,
        mode=Mode.ANY, deadline_days=last.deadline_days)
    users = _approvers(Rule.HR_FALLBACK, request.requester)
    if not users:
        backstop.status = StepStatus.PENDING
        backstop.save()
        _log(request, "no_approver", step=backstop, reason="No HR approver is available.")
        return
    StepApprover.objects.bulk_create(StepApprover(step=backstop, user=u) for u in users)
    _activate(request, backstop)


@transaction.atomic
def submit(*, request_type, source_id, requester, needed_by=None):
    workflow = Workflow.objects.filter(request_type=request_type, is_active=True).first()
    if workflow is None or not workflow.steps.exists():
        raise ValidationError(f"No approval route is set up for '{request_type}'.")
    request = ApprovalRequest.objects.create(
        workflow=workflow, requester=requester, request_type=request_type,
        source_id=str(source_id), needed_by=needed_by)
    for s in workflow.steps.all():
        RequestStep.objects.create(request=request, level=s.level, rule=s.rule, mode=s.mode,
                                   deadline_days=s.deadline_days)
    _log(request, "submitted", actor=requester.user)
    _set_status(request, Status.PENDING)
    _advance(request)
    return request


@transaction.atomic
def act(*, request, by, decision, reason=""):
    """decision: approve, reject or return."""
    if decision not in ("approve", "reject", "return"):
        raise ValidationError("Unknown decision.")
    request = _locked(request)
    if request.status != Status.PENDING:
        raise ValidationError("This request is not waiting for a decision.")
    step = request.steps.filter(round=request.round, status=StepStatus.PENDING).first()
    mine = step.approvers.filter(user=by, decision="").first() if step else None
    if mine is None or not by.is_active or by.pk == request.requester.user_id:
        raise PermissionDenied("You are not an approver at the current level.")
    if decision != "approve" and not reason.strip():
        raise ValidationError("Give a reason.")
    mine.decision, mine.decided_at = decision, timezone.now()
    mine.save()
    _log(request, decision, actor=by, step=step, reason=reason)
    if decision == "approve":
        if step.mode == Mode.ALL and step.approvers.filter(decision="").exists():
            return request
        step.status = StepStatus.APPROVED
        step.save()
        _advance(request)
    elif decision == "reject":
        step.status = StepStatus.REJECTED
        step.save()
        request.appeal_deadline = end_of_working_day_after(timezone.now(), APPEAL_DAYS, request.requester)
        _set_status(request, Status.REJECTED)
    else:
        step.status = StepStatus.RETURNED
        step.save()
        _set_status(request, Status.RETURNED)
    return request


@transaction.atomic
def resubmit(*, request, by):
    request = _locked(request)
    if request.status != Status.RETURNED or by.pk != request.requester.user_id:
        raise ValidationError("Only the requester can resubmit a returned request.")
    previous = list(request.steps.filter(round=request.round).exclude(rule=Rule.HR_FALLBACK))
    request.round += 1
    for s in previous:
        RequestStep.objects.create(request=request, round=request.round, level=s.level, rule=s.rule,
                                   mode=s.mode, deadline_days=s.deadline_days)
    _log(request, "resubmitted", actor=by)
    _set_status(request, Status.PENDING)
    _advance(request)
    return request


@transaction.atomic
def cancel(*, request, by):
    request = _locked(request)
    if by.pk != request.requester.user_id or request.status not in (Status.PENDING, Status.RETURNED):
        raise ValidationError("Only the requester can cancel an open request.")
    _log(request, "cancelled", actor=by)
    _set_status(request, Status.CANCELLED)
    return request


def _handles_hr_for(user, requester):
    if access.has_role(user, Role.HR_ADMIN):
        return True
    home = org.home_assignment(requester)
    return bool(home and access.has_role(user, Role.HR_OFFICER)
                and home.position.branch_id in access.officer_branch_ids(user))


@transaction.atomic
def appeal(*, request, by, reason, in_person=False):
    """Online by the requester, or in person and recorded by HR."""
    request = _locked(request)
    own = by.pk == request.requester.user_id
    if in_person and (own or not _handles_hr_for(by, request.requester)):
        raise PermissionDenied("HR records an appeal made in person.")
    if not in_person and not own:
        raise PermissionDenied("Only the requester can appeal online.")
    if request.status != Status.REJECTED or request.appealed_at:
        raise ValidationError("There is no rejection open to appeal.")
    if timezone.now() > request.appeal_deadline:
        raise ValidationError("The time to appeal has passed.")
    if not reason.strip():
        raise ValidationError("Give a reason.")
    request.appealed_at = timezone.now()
    request.save()
    _log(request, "appealed_in_person" if in_person else "appealed", actor=by, reason=reason)
    return request


@transaction.atomic
def decide_appeal(*, request, by, override, reason):
    """override=True approves the request; False lets the rejection stand."""
    request = _locked(request)
    if by.pk == request.requester.user_id:
        raise ValidationError("Nobody decides their own appeal.")
    if not (access.has_role(by, Role.OVERRIDE) and _handles_hr_for(by, request.requester)):
        raise PermissionDenied("You are not authorised to override this request.")
    if request.status != Status.REJECTED or not request.appealed_at or request.appeal_closed_at:
        raise ValidationError("There is no open appeal.")
    if not reason.strip():
        raise ValidationError("Give a reason.")
    request.appeal_closed_at = timezone.now()
    request.save()
    _log(request, "overridden" if override else "appeal_denied", actor=by, reason=reason)
    if override:
        _set_status(request, Status.APPROVED)  # the original rejection stays in the log
    return request


def process_deadlines():
    """Move overdue levels on. Never approves anything. Run on a schedule."""
    moved = 0
    overdue = RequestStep.objects.filter(status=StepStatus.PENDING, due_at__lt=timezone.now(),
                                         request__status=Status.PENDING).exclude(rule=Rule.HR_FALLBACK)
    for step_id, request_id in list(overdue.values_list("pk", "request_id")):
        with transaction.atomic():
            request = ApprovalRequest.objects.select_for_update().get(pk=request_id)
            step = RequestStep.objects.get(pk=step_id)
            if request.status != Status.PENDING or step.status != StepStatus.PENDING:
                continue
            step.status = StepStatus.TIMED_OUT
            step.save()
            _log(request, "timed_out", step=step)
            _advance(request)
            moved += 1
    return moved
