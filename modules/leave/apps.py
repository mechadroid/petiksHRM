from django.apps import AppConfig


class LeaveConfig(AppConfig):
    name = "modules.leave"

    def ready(self):
        from core.approvals import calendar
        from core.approvals import services as approvals
        from core.audit import signals as audit

        from . import services, summaries

        approvals.register("leave", services.on_approval_change)
        approvals.register("leave_cancel", services.on_cancellation_change)
        approvals.register_summary("leave", summaries.leave_summary)
        approvals.register_summary("leave_cancel", summaries.cancellation_summary)
        calendar.set_resolver(services.is_working_day)
        for name in ("LeaveType", "LeavePolicy", "LeaveSettings", "WorkCalendar", "Holiday",
                     "BranchCalendar", "EmployeeSchedule", "LeaveAdjustment", "LeaveRequest",
                     "LeaveCancellation"):
            audit.watch(f"leave.{name}")
