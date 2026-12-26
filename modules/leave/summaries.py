"""What an approver sees. Registered with Approvals, which knows nothing about leave."""
from .models import LeaveCancellation, LeaveRequest


def _facts(leave, title, reason, note=""):
    days = list(leave.days.all())
    return {"title": title, "start": leave.start_date, "end": leave.end_date,
            "days": sum(d.amount for d in days), "half_days": [d.date for d in days if d.amount < 1],
            "reason": reason, "note": note}


def leave_summary(request):
    leave = LeaveRequest.objects.select_related("leave_type").get(pk=int(request.source_id))
    note = "Check the supporting document." if leave.leave_type.requires_document else ""
    return _facts(leave, leave.leave_type.name, leave.reason, note)


def cancellation_summary(request):
    item = LeaveCancellation.objects.select_related("leave__leave_type").get(pk=int(request.source_id))
    return _facts(item.leave, f"Cancel approved {item.leave.leave_type.name.lower()}", item.reason,
                  "Approving returns the days to the employee.")
