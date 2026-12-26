"""Leave rules. Screens and APIs call these; nothing else writes leave tables."""
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from core.access import services as access
from core.access.models import Role
from core.approvals import services as approvals
from core.approvals.models import ApprovalRequest
from core.organization import services as org
from core.organization.models import Employee

from .models import (BranchCalendar, EmployeeSchedule, Holiday, LeaveAdjustment, LeaveCancellation,
                     LeaveLedger, LeavePolicy, LeaveRequest, LeaveRequestDay, LeaveSettings, LeaveType,
                     LimitBasis, WorkCalendar)

HOLDING = ("pending", "returned", "approved")
HALF, ONE, ZERO = Decimal("0.5"), Decimal("1"), Decimal("0")


# Calendars -----------------------------------------------------------------

def calendar_for(employee):
    own = EmployeeSchedule.objects.filter(employee=employee).first()
    if own:
        return own.calendar
    home = org.home_assignment(employee)
    branch = BranchCalendar.objects.filter(branch_id=home.position.branch_id).first() if home else None
    return branch.calendar if branch else WorkCalendar.objects.filter(is_default=True).first()


def is_holiday(employee, day):
    home = org.home_assignment(employee, day) or org.home_assignment(employee)
    branch = home.position.branch_id if home else None
    return Holiday.objects.filter(Q(branches__isnull=True) | Q(branches=branch), date=day).exists()


def is_working_day(employee, day):
    calendar = calendar_for(employee)
    works = calendar.works_on(day) if calendar else day.weekday() < 5
    return works and not is_holiday(employee, day)


# Years and balances --------------------------------------------------------

def year_basis():
    row = LeaveSettings.objects.filter(pk=1).first()
    return row.year_basis if row else LeaveSettings.Basis.CALENDAR


def leave_year(employee, day):
    if year_basis() == LeaveSettings.Basis.CALENDAR:
        return day.year
    hired = employee.hire_date
    passed = (day.month, day.day) >= (hired.month, hired.day)
    return day.year if passed else day.year - 1


def balance(employee, leave_type, year):
    total = LeaveLedger.objects.filter(
        employee=employee, leave_type=leave_type, leave_year=year).aggregate(t=Sum("amount"))["t"]
    return total or ZERO


def service_months(employee, day):
    hired = employee.hire_date
    return (day.year - hired.year) * 12 + day.month - hired.month - (day.day < hired.day)


def check_eligible(employee, leave_type, day):
    policy = LeavePolicy.objects.filter(leave_type=leave_type).first()
    if not leave_type.is_active or policy is None:
        raise ValidationError("This leave type is not available.")
    if employee.status != "active":
        raise ValidationError("Only active employees can file leave.")
    if service_months(employee, day) < policy.min_service_months:
        raise ValidationError(f"Needs {policy.min_service_months} months of service.")
    if policy.sex and employee.sex != policy.sex:
        raise ValidationError("Not eligible for this leave type.")
    if policy.married_only and employee.civil_status != "married":
        raise ValidationError("This leave is for married employees.")
    return policy


# Filing --------------------------------------------------------------------

def _days(employee, leave_type, start, end, half_days):
    if end < start:
        raise ValidationError("The end date is before the start date.")
    if (end - start).days > 366:
        raise ValidationError("One request cannot cover more than a year.")
    half_days = set(half_days)
    if half_days and not leave_type.half_day_allowed:
        raise ValidationError("This leave type is taken in whole days.")
    rows, day = [], start
    while day <= end:
        if leave_type.count_calendar_days or is_working_day(employee, day):
            rows.append((day, HALF if day in half_days else ONE))
        day += dt.timedelta(days=1)
    if not rows:
        raise ValidationError("There are no working days in those dates.")
    if half_days - {d for d, _ in rows}:
        raise ValidationError("A half day is not one of the days being taken.")
    return rows


def _check_overlap(leave, rows):
    mine = LeaveRequestDay.objects.filter(
        request__employee=leave.employee, request__status__in=HOLDING,
        date__in=[d for d, _ in rows]).exclude(request=leave)
    taken = {}
    for item in mine:
        taken[item.date] = taken.get(item.date, ZERO) + item.amount
    if any(taken.get(day, ZERO) + amount > ONE for day, amount in rows):
        raise ValidationError("Leave is already filed for some of these dates.")


def _check_limits(leave, policy):
    others = LeaveRequest.objects.filter(
        employee=leave.employee, leave_type=leave.leave_type, status__in=HOLDING).exclude(pk=leave.pk)
    if policy.max_times and others.count() >= policy.max_times:
        raise ValidationError(f"This leave can be taken {policy.max_times} times only.")
    if policy.days is None or policy.limit_basis == LimitBasis.BALANCE:
        return
    if policy.limit_basis == LimitBasis.PER_REQUEST:
        if leave.days.aggregate(t=Sum("amount"))["t"] > policy.days:
            raise ValidationError(f"The limit is {policy.days} days per request.")
        return
    for year in {d.date.year for d in leave.days.all()}:
        used = LeaveRequestDay.objects.filter(
            Q(request__in=others) | Q(request=leave), date__year=year).aggregate(t=Sum("amount"))["t"]
        if used > policy.days:
            raise ValidationError(f"The limit is {policy.days} days in {year}.")


def _sync_credits(leave, hold):
    """Make the ledger match: credits held while open or approved, returned otherwise."""
    policy = leave.leave_type.policy
    if policy.limit_basis != LimitBasis.BALANCE:
        return
    wanted = {}
    if hold:
        for day in leave.days.all():
            wanted[day.leave_year] = wanted.get(day.leave_year, ZERO) - day.amount
    held = {r["leave_year"]: r["t"] for r in
            leave.ledger.values("leave_year").annotate(t=Sum("amount")).order_by()}
    for year in sorted(set(wanted) | set(held)):
        change = wanted.get(year, ZERO) - held.get(year, ZERO)
        if not change:
            continue
        available = balance(leave.employee, leave.leave_type, year)
        if change < 0 and available + change < 0 and not leave.negative_allowed_by_id:
            raise ValidationError(f"Not enough credits: {available} available for {year}.")
        LeaveLedger.objects.create(
            employee=leave.employee, leave_type=leave.leave_type, leave_year=year, amount=change,
            kind="reserve" if change < 0 else "release", request=leave,
            reason=f"Leave request {leave.pk}")


def _set_days(leave, start, end, half_days):
    rows = _days(leave.employee, leave.leave_type, start, end, half_days)
    _check_overlap(leave, rows)
    leave.days.all().delete()
    LeaveRequestDay.objects.bulk_create(
        LeaveRequestDay(request=leave, date=d, amount=a, leave_year=leave_year(leave.employee, d))
        for d, a in rows)


def _starts_at(day):
    return timezone.make_aware(dt.datetime.combine(day, dt.time(0, 0)))


def _employee_of(user):
    employee = Employee.objects.filter(user=user).first()
    if employee is None:
        raise PermissionDenied("This login is not linked to an employee.")
    return Employee.objects.select_for_update().get(pk=employee.pk)  # one filing at a time


@transaction.atomic
def file_leave(*, by, leave_type, start, end, half_days=(), reason=""):
    employee = _employee_of(by)
    policy = check_eligible(employee, leave_type, start)
    leave = LeaveRequest.objects.create(
        employee=employee, leave_type=leave_type, start_date=start, end_date=end, reason=reason)
    _set_days(leave, start, end, half_days)
    _check_limits(leave, policy)
    _sync_credits(leave, hold=True)
    approval = approvals.submit(request_type="leave", source_id=leave.pk, requester=employee,
                                needed_by=_starts_at(start))
    leave.refresh_from_db()
    leave.approval_id = approval.pk
    leave.save(update_fields=["approval_id"])
    return leave


@transaction.atomic
def resubmit_leave(*, by, leave, start, end, half_days=(), reason=None):
    employee = _employee_of(by)
    leave = LeaveRequest.objects.select_for_update().get(pk=leave.pk, employee=employee)
    if leave.status != "returned":
        raise ValidationError("Only a returned request can be changed.")
    policy = check_eligible(employee, leave.leave_type, start)
    _sync_credits(leave, hold=False)
    leave.start_date, leave.end_date = start, end
    leave.reason = leave.reason if reason is None else reason
    _set_days(leave, start, end, half_days)
    _check_limits(leave, policy)
    leave.save()
    _sync_credits(leave, hold=True)
    ApprovalRequest.objects.filter(pk=leave.approval_id).update(needed_by=_starts_at(start))
    approvals.resubmit(request=ApprovalRequest.objects.get(pk=leave.approval_id), by=by)
    leave.refresh_from_db()
    return leave


def cancel_leave(*, by, leave):
    approvals.cancel(request=ApprovalRequest.objects.get(pk=leave.approval_id), by=by)
    leave.refresh_from_db()
    return leave


def on_approval_change(request):
    """Runs inside the approval's transaction, so the two cannot disagree."""
    leave = LeaveRequest.objects.select_for_update().get(pk=int(request.source_id))
    leave.status = request.status
    hold = request.status in HOLDING
    if hold and request.appealed_at:  # reinstated after a rejection: check everything again
        _check_overlap(leave, [(d.date, d.amount) for d in leave.days.all()])
        _check_limits(leave, leave.leave_type.policy)
    _sync_credits(leave, hold)
    leave.save()


@transaction.atomic
def request_cancellation(*, by, leave, reason):
    """Approved leave that has not started. The supervisor decides."""
    employee = _employee_of(by)
    leave = LeaveRequest.objects.select_for_update().get(pk=leave.pk, employee=employee)
    if leave.status != "approved":
        raise ValidationError("Only approved leave needs a cancellation request.")
    _check_not_started(leave)
    if not reason.strip():
        raise ValidationError("Give a reason.")
    if leave.cancellations.filter(status__in=["pending", "returned"]).exists():
        raise ValidationError("A cancellation is already waiting.")
    item = LeaveCancellation.objects.create(leave=leave, reason=reason)
    approval = approvals.submit(request_type="leave_cancel", source_id=item.pk, requester=employee,
                                needed_by=_starts_at(leave.start_date))
    item.refresh_from_db()
    item.approval_id = approval.pk
    item.save(update_fields=["approval_id"])
    return item


def _check_not_started(leave):
    if leave.start_date <= timezone.localdate():
        raise ValidationError("This leave has already started. Ask HR for an adjustment.")


def on_cancellation_change(request):
    item = LeaveCancellation.objects.select_for_update().get(pk=int(request.source_id))
    item.status = request.status
    item.save()
    if request.status == "approved":
        leave = LeaveRequest.objects.select_for_update().get(pk=item.leave_id)
        _check_not_started(leave)
        leave.status = "cancelled"
        _sync_credits(leave, hold=False)
        leave.save()


def _is_hr_for(user, employee):
    if access.has_role(user, Role.HR_ADMIN):
        return True
    home = org.home_assignment(employee)
    return bool(home and access.has_role(user, Role.HR_OFFICER)
                and home.position.branch_id in access.officer_branch_ids(user))


@transaction.atomic
def allow_negative(*, by, leave, reason):
    """HR's exception, needed before credits can go below zero."""
    if not _is_hr_for(by, leave.employee) or by.pk == leave.employee.user_id:
        raise PermissionDenied("HR decides this, and never for their own leave.")
    if not reason.strip():
        raise ValidationError("Give a reason.")
    leave.negative_allowed_by, leave.negative_reason = by, reason
    leave.save()


# Adjustments and proposals -------------------------------------------------

@transaction.atomic
def request_adjustment(*, by, employee, leave_type, year, amount, reason):
    if not _is_hr_for(by, employee):
        raise PermissionDenied("Only HR enters adjustments, within their branches.")
    if not amount or not reason.strip():
        raise ValidationError("Give an amount and a reason.")
    return LeaveAdjustment.objects.create(
        employee=employee, leave_type=leave_type, leave_year=year, amount=amount,
        reason=reason, made_by=by)


@transaction.atomic
def decide_adjustment(*, by, adjustment, approve):
    item = LeaveAdjustment.objects.select_for_update().get(pk=adjustment.pk)
    if item.status != LeaveAdjustment.Status.PENDING:
        raise ValidationError("Already decided.")
    if by.pk == item.employee.user_id:
        raise ValidationError("Nobody confirms their own credits.")
    if item.made_by_id:  # entered by a person: a second person confirms
        if by.pk == item.made_by_id:
            raise ValidationError("A second person must confirm.")
        if not access.has_role(by, Role.HR_ADMIN, Role.CONFIRMER):
            raise PermissionDenied("Only an HR Admin or designated confirmer may confirm.")
    elif not _is_hr_for(by, item.employee):  # proposed by the system: HR reviews
        raise PermissionDenied("HR reviews proposals.")
    lines = [item]
    pair = {"carry_out": "carry_in", "carry_in": "carry_out"}.get(item.kind)
    if pair and not item.made_by_id:  # both halves of a carry-over are decided together
        lines += list(LeaveAdjustment.objects.select_for_update().filter(
            employee=item.employee, leave_type=item.leave_type, kind=pair, period=item.period,
            made_by=None, status=LeaveAdjustment.Status.PENDING))
    for line in lines:
        # A proposal can be out of date by the time it is reviewed.
        if (approve and not line.made_by_id and line.amount < 0
                and balance(line.employee, line.leave_type, line.leave_year) + line.amount < 0):
            raise ValidationError("The balance has changed. Reject this and propose again.")
    for line in lines:
        line.status = LeaveAdjustment.Status.POSTED if approve else LeaveAdjustment.Status.REJECTED
        line.decided_by, line.decided_at = by, timezone.now()
        line.save()
        if approve:
            LeaveLedger.objects.create(
                employee=line.employee, leave_type=line.leave_type, leave_year=line.leave_year,
                amount=line.amount, kind=line.kind, reason=line.reason, posted_by=by)
    item.refresh_from_db()
    return item


def _propose(employee, leave_type, year, kind, period, amount, reason):
    _, created = LeaveAdjustment.objects.get_or_create(
        employee=employee, leave_type=leave_type, leave_year=year, kind=kind, period=period,
        made_by=None, defaults={"amount": amount, "reason": reason})
    return int(created)


@transaction.atomic
def propose_accruals(leave_type, on=None):
    """Suggest credits for eligible employees. Nothing counts until HR posts it."""
    on = on or timezone.localdate()
    policy = leave_type.policy
    if policy.limit_basis != LimitBasis.BALANCE or not policy.days or not leave_type.is_active:
        return 0
    made = 0
    for employee in Employee.objects.filter(status="active"):
        try:
            check_eligible(employee, leave_type, on)
        except ValidationError:
            continue
        year = leave_year(employee, on)
        if policy.accrual == LeavePolicy.Accrual.MONTHLY:
            amount = (policy.days / 12).quantize(Decimal("0.01"), ROUND_HALF_UP)
            period = f"{on:%Y-%m}"
        else:
            amount, period = policy.days, str(year)
        made += _propose(employee, leave_type, year, "accrual", period, amount, f"Accrual {period}")
    return made


@transaction.atomic
def propose_year_end(leave_type, year):
    """Carry over up to the limit; the rest is paid in cash or lapses. HR reviews each line."""
    made = 0
    for employee in Employee.objects.exclude(status="separated"):
        left = balance(employee, leave_type, year)
        if left <= 0:
            continue
        policy = leave_type.policy
        carry = min(left, policy.max_carry_over)
        rest = left - carry
        key = str(year)
        if carry:
            made += _propose(employee, leave_type, year, "carry_out", key, -carry, f"Carried to {year + 1}")
            made += _propose(employee, leave_type, year + 1, "carry_in", key, carry, f"Carried from {year}")
        if rest:
            kind = "cash_out" if policy.cash_convertible else "forfeit"
            made += _propose(employee, leave_type, year, kind, key, -rest, f"Year end {year}")
    return made
