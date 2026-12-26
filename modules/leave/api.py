"""Leave self-service. An employee only ever reaches their own records."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Sum
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api.utils import user_name
from core.approvals import services as approvals
from core.approvals.models import ApprovalRequest
from core.organization.models import Employee

from . import services
from .models import LeaveLedger, LeaveRequest, LeaveType, LimitBasis

OPEN = ("pending", "returned")


class LeaveDates(serializers.Serializer):
    start = serializers.DateField()
    end = serializers.DateField()
    half_days = serializers.ListField(child=serializers.DateField(), required=False, default=list,
                                      max_length=2)
    reason = serializers.CharField(required=False, allow_blank=True, default="", max_length=1000)


class NewLeave(LeaveDates):
    type = serializers.IntegerField()


class Reason(serializers.Serializer):
    reason = serializers.CharField(max_length=1000)


def _valid(serializer_class, request):
    data = serializer_class(data=request.data)
    data.is_valid(raise_exception=True)
    return data.validated_data


def _me(request):
    employee = Employee.objects.filter(user=request.user).first()
    if employee is None:
        raise PermissionDenied("This login is not linked to an employee.")
    return employee


def _mine(request, pk):
    return LeaveRequest.objects.get(pk=pk, employee=_me(request))  # others' records: "not found"


def _approval(approval_id):
    return ApprovalRequest.objects.filter(pk=approval_id).first()


def _history(approval):
    if approval is None:
        return []
    return [{"at": e.at, "action": e.action, "by": user_name(e.actor) if e.actor else "System",
             "reason": e.reason}
            for e in approval.log.select_related("actor__employee")]


def _waiting_on(approval):
    if approval is None or approval.status != "pending":
        return []
    step = approval.steps.filter(round=approval.round, status="pending").first()
    if step is None:
        return []
    return [user_name(a.user) for a in step.approvers.filter(decision="").select_related("user__employee")]


def _leave(item):
    approval = _approval(item.approval_id)
    today = timezone.localdate()
    open_cancel = item.cancellations.filter(status__in=OPEN).first()
    last_cancel = open_cancel or item.cancellations.first()
    cancel_approval = _approval(last_cancel.approval_id) if last_cancel else None
    days = list(item.days.all())
    rejected = item.status == "rejected" and approval is not None
    return {
        "id": item.pk,
        "type": item.leave_type.name,
        "type_id": item.leave_type_id,
        "start": item.start_date,
        "end": item.end_date,
        "days": sum(d.amount for d in days),
        "half_days": [d.date for d in days if d.amount < 1],
        "reason": item.reason,
        "status": item.status,
        "waiting_on": _waiting_on(approval),
        "history": _history(approval),
        "can_cancel": item.status in OPEN,
        "can_resubmit": item.status == "returned",
        "can_request_cancel": item.status == "approved" and item.start_date > today and not open_cancel,
        "can_appeal": bool(rejected and not approval.appealed_at and approval.appeal_deadline
                           and timezone.now() <= approval.appeal_deadline),
        "appeal_deadline": approval.appeal_deadline if rejected else None,
        "appeal_waiting": bool(rejected and approval.appealed_at and not approval.appeal_closed_at),
        "cancellation": None if not last_cancel else {
            "status": last_cancel.status,
            "reason": last_cancel.reason,
            "waiting_on": _waiting_on(cancel_approval),
            "history": _history(cancel_approval),
        },
    }


class Types(APIView):
    """Leave types I may file, with my credits."""

    def get(self, request):
        employee = _me(request)
        today = timezone.localdate()
        year = services.leave_year(employee, today)
        result = []
        for kind in LeaveType.objects.filter(is_active=True).select_related("policy").order_by("name"):
            try:
                policy = services.check_eligible(employee, kind, today)
            except ValidationError:
                continue
            uses_balance = policy.limit_basis == LimitBasis.BALANCE
            balances = []
            if uses_balance:
                rows = (LeaveLedger.objects.filter(employee=employee, leave_type=kind, leave_year__gte=year)
                        .values("leave_year").annotate(total=Sum("amount")).order_by("leave_year"))
                totals = {r["leave_year"]: r["total"] for r in rows}
                totals.setdefault(year, 0)
                balances = [{"year": y, "available": totals[y]} for y in sorted(totals)]
            result.append({
                "id": kind.pk, "name": kind.name, "half_day_allowed": kind.half_day_allowed,
                "requires_document": kind.requires_document, "balances": balances,
                "limit": None if uses_balance or policy.days is None else
                         f"Up to {policy.days.normalize():f} days " +
                         ("per request" if policy.limit_basis == LimitBasis.PER_REQUEST else "a year"),
            })
        return Response(result)


class Requests(APIView):
    def get(self, request):
        items = (LeaveRequest.objects.filter(employee=_me(request))
                 .select_related("leave_type").prefetch_related("days", "cancellations")[:50])
        return Response([_leave(i) for i in items])

    def post(self, request):
        data = _valid(NewLeave, request)
        item = services.file_leave(
            by=request.user, leave_type=LeaveType.objects.get(pk=data["type"]), start=data["start"],
            end=data["end"], half_days=data["half_days"], reason=data["reason"])
        return Response(_leave(item), status=201)


class Cancel(APIView):
    """Open request: cancelled at once."""

    def post(self, request, pk):
        services.cancel_leave(by=request.user, leave=_mine(request, pk))
        return Response(status=204)


class Resubmit(APIView):
    def post(self, request, pk):
        data = _valid(LeaveDates, request)
        services.resubmit_leave(by=request.user, leave=_mine(request, pk), **data)
        return Response(status=204)


class RequestCancellation(APIView):
    """Approved leave: the supervisor decides."""

    def post(self, request, pk):
        data = _valid(Reason, request)
        services.request_cancellation(by=request.user, leave=_mine(request, pk), **data)
        return Response(status=204)


class WithdrawCancellation(APIView):
    def post(self, request, pk):
        item = _mine(request, pk).cancellations.filter(status__in=OPEN).first()
        if item is None:
            return Response({"detail": "There is no cancellation waiting."}, status=400)
        approvals.cancel(request=_approval(item.approval_id), by=request.user)
        return Response(status=204)


class Appeal(APIView):
    def post(self, request, pk):
        data = _valid(Reason, request)
        approval = _approval(_mine(request, pk).approval_id)
        approvals.appeal(request=approval, by=request.user, **data)
        return Response(status=204)
