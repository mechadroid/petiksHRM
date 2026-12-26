import datetime as dt
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, connection
from django.utils import timezone

from core.access import services as access
from core.access.models import Role
from core.approvals import services as approvals
from core.approvals.models import ApprovalRequest
from modules.leave import models as lm
from modules.leave import services as leave

from .test_access import people, sign_in  # noqa: F401
from .test_approvals import team  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def setup(team):  # noqa: F811
    team["flow"].__class__.objects.filter(pk=team["flow"].pk).update(request_type="leave")
    kind = lm.LeaveType.objects.get(code="vacation")
    start = timezone.localdate() + dt.timedelta(days=30)
    start += dt.timedelta(days=-start.weekday() % 7)  # a Monday
    year = start.year
    item = leave.request_adjustment(by=team["hradmin"], employee=team["me"], leave_type=kind,
                                    year=year, amount=Decimal("3"), reason="Opening balance")
    grant = access.request_grant(by=team["tadmin"], user=team["third"], role=Role.CONFIRMER)
    access.decide_grant(by=team["hradmin"], grant=grant, approve=True)
    leave.decide_adjustment(by=team["third"], adjustment=item, approve=True)
    return dict(team, kind=kind, mon=start, year=year)


def file(setup, first=0, last=0, **extra):
    return leave.file_leave(by=setup["staff"], leave_type=setup["kind"],
                            start=setup["mon"] + dt.timedelta(days=first),
                            end=setup["mon"] + dt.timedelta(days=last), **extra)


def left(setup):
    return leave.balance(setup["me"], setup["kind"], setup["year"])


def approval(item):
    return ApprovalRequest.objects.get(pk=item.approval_id)


def decide(setup, item, who, decision="approve", **extra):
    approvals.act(request=approval(item), by=setup[who], decision=decision, **extra)
    item.refresh_from_db()


def test_defaults_are_preloaded_without_invented_numbers(setup):
    assert lm.LeaveType.objects.count() == 8
    assert lm.LeavePolicy.objects.get(leave_type__code="sil").days == 5
    assert lm.LeavePolicy.objects.get(leave_type__code="vacation").days == 0


def test_thin_path_file_approve_balance(setup):
    item = file(setup, 0, 1)
    assert item.status == "pending" and left(setup) == 1
    decide(setup, item, "boss")
    decide(setup, item, "hradmin")
    assert item.status == "approved" and left(setup) == 1


def test_reserved_credits_cannot_be_spent_twice(setup):
    file(setup, 0, 1)
    with pytest.raises(ValidationError):
        file(setup, 2, 3)
    assert left(setup) == 1 and lm.LeaveRequest.objects.count() == 1


def test_rejection_and_cancellation_release_credits(setup):
    item = file(setup, 0, 0)
    decide(setup, item, "boss", "reject", reason="Short staffed")
    assert item.status == "rejected" and left(setup) == 3
    other = file(setup, 1, 1)
    leave.cancel_leave(by=setup["staff"], leave=other)
    assert left(setup) == 3


def test_half_days_weekends_holidays_and_overlap(setup):
    lm.Holiday.objects.create(date=setup["mon"] + dt.timedelta(days=1), name="Holiday")
    item = file(setup, 0, 2, half_days=[setup["mon"]])
    assert [d.amount for d in item.days.all()] == [Decimal("0.5"), Decimal("1.0")]
    assert left(setup) == Decimal("1.5")
    with pytest.raises(ValidationError):
        file(setup, 2, 2)
    with pytest.raises(ValidationError):
        file(setup, 5, 6)  # weekend


def test_return_then_resubmit_with_new_dates(setup):
    item = file(setup, 0, 1)
    decide(setup, item, "boss", "return", reason="One day only")
    assert left(setup) == 1
    item = leave.resubmit_leave(by=setup["staff"], leave=item, start=setup["mon"], end=setup["mon"])
    assert item.status == "pending" and left(setup) == 2


def test_override_rechecks_the_balance(setup):
    right = access.request_grant(by=setup["tadmin"], user=setup["third"], role=Role.HR_ADMIN)
    access.decide_grant(by=setup["hradmin"], grant=right, approve=True)
    allow = access.request_grant(by=setup["tadmin"], user=setup["third"], role=Role.OVERRIDE)
    access.decide_grant(by=setup["hradmin"], grant=allow, approve=True)
    first = file(setup, 0, 1)
    decide(setup, first, "boss", "reject", reason="No")
    file(setup, 2, 3)  # spends the released credits
    approvals.appeal(request=approval(first), by=setup["staff"], reason="Please")
    with pytest.raises(ValidationError):
        approvals.decide_appeal(request=approval(first), by=setup["third"], override=True, reason="ok")
    assert approval(first).status == "rejected"  # nothing half done
    leave.allow_negative(by=setup["third"], leave=first, reason="Family matter")
    approvals.decide_appeal(request=approval(first), by=setup["third"], override=True, reason="ok")
    assert left(setup) == -1


def test_adjustments_need_a_second_person(setup):
    item = leave.request_adjustment(by=setup["hradmin"], employee=setup["me"], leave_type=setup["kind"],
                                    year=setup["year"], amount=Decimal("2"), reason="Correction")
    with pytest.raises(ValidationError):
        leave.decide_adjustment(by=setup["hradmin"], adjustment=item, approve=True)
    with pytest.raises(PermissionDenied):
        leave.decide_adjustment(by=setup["boss"], adjustment=item, approve=True)
    assert left(setup) == 3


def test_accruals_are_only_proposals_until_posted(setup):
    sil = lm.LeaveType.objects.get(code="sil")
    year = timezone.localdate().year
    assert leave.propose_accruals(sil) >= 1
    assert leave.propose_accruals(sil) == 0  # never twice
    assert leave.balance(setup["me"], sil, year) == 0
    item = lm.LeaveAdjustment.objects.get(employee=setup["me"], leave_type=sil)
    leave.decide_adjustment(by=setup["hradmin"], adjustment=item, approve=True)
    assert leave.balance(setup["me"], sil, year) == 5


def test_ledger_is_append_only_and_screens_open(setup):
    with pytest.raises(DatabaseError), connection.cursor() as cursor:
        cursor.execute("UPDATE leave_leaveledger SET amount = 100")
    browser = sign_in("hradmin")
    for name in ("leavetype", "leavesettings", "workcalendar", "branchcalendar", "employeeschedule",
                 "holiday", "leaverequest", "leaveledger", "leaveadjustment"):
        assert browser.get(f"/admin/leave/{name}/").status_code == 200, name
    for name in ("leavetype", "holiday", "leaveadjustment"):
        assert browser.get(f"/admin/leave/{name}/add/").status_code == 200, name
    assert sign_in("tadmin").get("/admin/leave/leaveledger/").status_code == 403


def test_carry_over_is_posted_as_a_pair(setup):
    lm.LeavePolicy.objects.filter(leave_type=setup["kind"]).update(max_carry_over=2)
    kind = lm.LeaveType.objects.get(pk=setup["kind"].pk)
    year = setup["year"]
    assert leave.propose_year_end(kind, year) == 3  # out, in, and the lapsing day
    first = lm.LeaveAdjustment.objects.get(kind="carry_in", status="pending")
    leave.decide_adjustment(by=setup["hradmin"], adjustment=first, approve=True)
    assert leave.balance(setup["me"], kind, year) == 1
    assert leave.balance(setup["me"], kind, year + 1) == 2


def approved_leave(setup):
    item = file(setup, 0, 1)
    decide(setup, item, "boss")
    decide(setup, item, "hradmin")
    return item


def test_cancelling_approved_leave_needs_the_supervisor(setup):
    item = approved_leave(setup)
    with pytest.raises(ValidationError):
        leave.cancel_leave(by=setup["staff"], leave=item)  # no direct cancel once approved
    asked = leave.request_cancellation(by=setup["staff"], leave=item, reason="Plans changed")
    assert left(setup) == 1  # nothing returned yet
    with pytest.raises(ValidationError):
        leave.request_cancellation(by=setup["staff"], leave=item, reason="Again")
    approvals.act(request=ApprovalRequest.objects.get(pk=asked.approval_id), by=setup["boss"],
                  decision="approve")
    item.refresh_from_db()
    assert item.status == "cancelled" and left(setup) == 3


def test_refused_cancellation_keeps_the_leave_and_can_be_asked_again(setup):
    item = approved_leave(setup)
    asked = leave.request_cancellation(by=setup["staff"], leave=item, reason="Plans changed")
    approvals.act(request=ApprovalRequest.objects.get(pk=asked.approval_id), by=setup["boss"],
                  decision="reject", reason="Cover already booked")
    item.refresh_from_db()
    assert item.status == "approved" and left(setup) == 1
    leave.request_cancellation(by=setup["staff"], leave=item, reason="Really")


def test_started_leave_cannot_be_cancelled(setup):
    item = approved_leave(setup)
    lm.LeaveRequest.objects.filter(pk=item.pk).update(start_date=timezone.localdate())
    with pytest.raises(ValidationError):
        leave.request_cancellation(by=setup["staff"], leave=item, reason="Late")
