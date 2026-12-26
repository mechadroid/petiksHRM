from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from core.access import services as access
from core.access.permissions import Role, RoleGated
from core.organization import services as org
from core.organization.models import Employee

from . import models, services

HR = (Role.HR_ADMIN, Role.HR_OFFICER)


def employees_of(user):
    """Ids an officer may work with; None means everyone."""
    if access.has_role(user, Role.HR_ADMIN):
        return None
    return org.current_assignments().filter(
        is_home=True, position__branch_id__in=access.officer_branch_ids(user)).values("employee_id")


def explain(error):
    return " ".join(getattr(error, "messages", [str(error)]))


class Setup(RoleGated, admin.ModelAdmin):
    view_roles = HR
    edit_roles = delete_roles = (Role.HR_ADMIN,)


class PolicyInline(RoleGated, admin.StackedInline):
    model = models.LeavePolicy
    view_roles = HR
    edit_roles = (Role.HR_ADMIN,)


@admin.register(models.LeaveType)
class LeaveTypeAdmin(Setup):
    list_display = ("name", "code", "is_paid", "is_active")
    inlines = [PolicyInline]
    actions = ["accruals", "year_end"]

    def has_propose_permission(self, request):
        return self._may(request, (Role.HR_ADMIN,))

    @admin.action(description="Propose accruals as of today", permissions=["propose"])
    def accruals(self, request, queryset):
        made = sum(services.propose_accruals(t) for t in queryset)
        self.message_user(request, f"{made} proposals waiting for review under Leave adjustments.")

    @admin.action(description="Propose year end for last year", permissions=["propose"])
    def year_end(self, request, queryset):
        year = timezone.localdate().year - 1
        made = sum(services.propose_year_end(t, year) for t in queryset)
        self.message_user(request, f"{made} proposals for {year} waiting for review.")


@admin.register(models.LeaveSettings)
class SettingsAdmin(Setup):
    def has_add_permission(self, request):
        return super().has_add_permission(request) and not models.LeaveSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        obj.pk = 1
        super().save_model(request, obj, form, change)


@admin.register(models.WorkCalendar, models.BranchCalendar, models.EmployeeSchedule)
class CalendarAdmin(Setup):
    pass


@admin.register(models.Holiday)
class HolidayAdmin(Setup):
    list_display = ("date", "name", "kind")
    date_hierarchy = "date"


class ReadOnlyForHr(RoleGated, admin.ModelAdmin):
    view_roles = HR

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        rows = super().get_queryset(request)
        ids = employees_of(request.user)
        return rows if ids is None else rows.filter(employee_id__in=ids)


@admin.register(models.LeaveRequest)
class RequestAdmin(ReadOnlyForHr):
    list_display = ("employee", "leave_type", "start_date", "end_date", "status")
    list_filter = ("status", "leave_type")


@admin.register(models.LeaveLedger)
class LedgerAdmin(ReadOnlyForHr):
    list_display = ("at", "employee", "leave_type", "leave_year", "amount", "kind", "reason")
    list_filter = ("leave_year", "leave_type", "kind")
    search_fields = ("employee__employee_number", "employee__last_name")


class AdjustmentForm(forms.ModelForm):
    class Meta:
        model = models.LeaveAdjustment
        fields = ("employee", "leave_type", "leave_year", "amount", "reason")


@admin.register(models.LeaveAdjustment)
class AdjustmentAdmin(RoleGated, admin.ModelAdmin):
    view_roles = (Role.HR_ADMIN, Role.HR_OFFICER, Role.CONFIRMER)
    edit_roles = HR
    form = AdjustmentForm
    list_display = ("employee", "leave_type", "leave_year", "amount", "kind", "status", "made_by")
    list_filter = ("status", "kind", "leave_type")
    actions = ["post", "reject"]

    def has_change_permission(self, request, obj=None):
        return False

    def has_decide_permission(self, request):
        return self._may(request, self.view_roles)  # the service applies the exact rule

    def get_queryset(self, request):
        rows = super().get_queryset(request)
        if access.has_role(request.user, Role.HR_ADMIN):
            return rows
        if access.has_role(request.user, Role.HR_OFFICER):
            return rows.filter(employee_id__in=employees_of(request.user))
        return rows.filter(status="pending", made_by__isnull=False)  # confirmers: only what awaits

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "employee":
            ids = employees_of(request.user)
            kwargs["queryset"] = Employee.objects.all() if ids is None else Employee.objects.filter(pk__in=ids)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        saved = services.request_adjustment(
            by=request.user, employee=obj.employee, leave_type=obj.leave_type, year=obj.leave_year,
            amount=obj.amount, reason=obj.reason)
        obj.pk = saved.pk
        obj._state.adding = False

    def _decide(self, request, queryset, approve):
        done = 0
        for item in queryset:
            item.refresh_from_db()
            if item.status != "pending":
                continue  # already decided with its other half
            try:
                services.decide_adjustment(by=request.user, adjustment=item, approve=approve)
                done += 1
            except (ValidationError, PermissionDenied) as error:
                self.message_user(request, f"{item}: {explain(error)}", messages.ERROR)
        self.message_user(request, f"{done} done.")

    @admin.action(description="Confirm and post", permissions=["decide"])
    def post(self, request, queryset):
        self._decide(request, queryset, True)

    @admin.action(description="Reject", permissions=["decide"])
    def reject(self, request, queryset):
        self._decide(request, queryset, False)


@admin.register(models.LeaveCancellation)
class CancellationAdmin(ReadOnlyForHr):
    list_display = ("leave", "status", "filed_at")

    def get_queryset(self, request):
        rows = admin.ModelAdmin.get_queryset(self, request)
        ids = employees_of(request.user)
        return rows if ids is None else rows.filter(leave__employee_id__in=ids)
