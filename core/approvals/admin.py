from django.contrib import admin

from core.access import services as access
from core.access.permissions import Role, RoleGated
from core.organization import services as org

from .models import ApprovalLog, ApprovalRequest, Workflow, WorkflowStep


def _used(workflow):
    return workflow is not None and workflow.requests.exists()


class StepInline(RoleGated, admin.TabularInline):
    model = WorkflowStep
    view_roles = edit_roles = delete_roles = (Role.HR_ADMIN,)
    extra = 0

    # A route that requests already follow is frozen: make a new version instead.
    def has_add_permission(self, request, obj=None):
        return not _used(obj) and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return not _used(obj) and super().has_change_permission(request)

    def has_delete_permission(self, request, obj=None):
        return not _used(obj) and super().has_delete_permission(request)


@admin.register(Workflow)
class WorkflowAdmin(RoleGated, admin.ModelAdmin):
    view_roles = edit_roles = (Role.HR_ADMIN,)
    list_display = ("request_type", "version", "is_active")
    inlines = [StepInline]

    def get_readonly_fields(self, request, obj=None):
        return ("request_type", "version") if _used(obj) else ()


class LogInline(RoleGated, admin.TabularInline):
    model = ApprovalLog
    view_roles = (Role.HR_ADMIN, Role.HR_OFFICER)
    fields = readonly_fields = ("at", "actor", "action", "level", "reason")
    extra = 0


@admin.register(ApprovalRequest)
class RequestAdmin(RoleGated, admin.ModelAdmin):
    """Read-only for HR. Approvers will act through the app, not here."""

    view_roles = (Role.HR_ADMIN, Role.HR_OFFICER)
    list_display = ("request_type", "requester", "status", "created_at")
    list_filter = ("status", "request_type")
    inlines = [LogInline]

    def get_queryset(self, request):
        requests = super().get_queryset(request)
        if access.has_role(request.user, Role.HR_ADMIN):
            return requests
        here = org.current_assignments().filter(
            is_home=True, position__branch_id__in=access.officer_branch_ids(request.user))
        return requests.filter(requester_id__in=here.values("employee_id"))
