import datetime

from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.utils import timezone

from core.access import services as access
from core.access.permissions import Role, RoleGated

from . import models, services

HR = (Role.HR_ADMIN, Role.HR_OFFICER)


class StructureAccess(RoleGated):
    view_roles = HR
    edit_roles = delete_roles = (Role.HR_ADMIN,)


def officer_scope(user):
    """None means every branch; otherwise the officer's branch ids."""
    return None if access.has_role(user, Role.HR_ADMIN) else access.officer_branch_ids(user)


@admin.register(models.Company, models.JobTitle, models.EmploymentType)
class NameAdmin(StructureAccess, admin.ModelAdmin):
    list_display = ("name", "is_active")
    search_fields = ("name",)


@admin.register(models.Branch, models.Department)
class CompanyChildAdmin(StructureAccess, admin.ModelAdmin):
    list_display = ("name", "company", "is_active")
    search_fields = ("name",)


@admin.register(models.Position)
class PositionAdmin(StructureAccess, admin.ModelAdmin):
    list_display = ("name", "job_title", "department", "branch", "reports_to")
    search_fields = ("name",)


@admin.register(models.EmployeeNumberFormat)
class NumberFormatAdmin(StructureAccess, admin.ModelAdmin):
    list_display = ("__str__", "prefix", "digits", "next_number")

    def has_add_permission(self, request):
        return super().has_add_permission(request) and not models.EmployeeNumberFormat.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        obj.pk = 1
        super().save_model(request, obj, form, change)


class EmployeeForm(forms.ModelForm):
    effective_date = forms.DateField(required=False, help_text="For a change of type or status. Blank means today.")

    class Meta:
        model = models.Employee
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "employee_number" in self.fields:
            self.fields["employee_number"].required = False
            self.fields["employee_number"].help_text = "Leave blank to generate one."

    def clean(self):
        data = super().clean()
        if self.instance.pk and {"employment_type", "status"} & set(self.changed_data):
            day = data.get("effective_date") or timezone.localdate()
            latest = self.instance.history.last()
            if day > timezone.localdate():
                raise ValidationError("Future-dated changes are not supported yet.")
            if latest and day < latest.effective_date:
                raise ValidationError(f"Date the change {latest.effective_date} or later.")
        return data


class AssignmentFormSet(forms.BaseInlineFormSet):
    scope = None  # set per request

    def _construct_form(self, i, **kwargs):
        form = super()._construct_form(i, **kwargs)
        form.instance.checked_as_a_set = True
        return form

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        if self.scope is not None:
            for form in self.forms:
                position = form.cleaned_data.get("position")
                if form.has_changed() and position and position.branch_id not in self.scope:
                    raise ValidationError("You can only change assignments in your own branches.")
            if self.instance._state.adding and not any(
                    f.cleaned_data.get("is_home") for f in self.forms):
                raise ValidationError("Add a home assignment in one of your branches.")
        homes = sorted(
            ((f.cleaned_data["start_date"], f.cleaned_data.get("end_date") or datetime.date.max)
             for f in self.forms if f.cleaned_data.get("is_home")),
        )
        for (_, earlier_end), (later_start, _) in zip(homes, homes[1:]):
            if later_start <= earlier_end:
                raise ValidationError(
                    "Home assignments overlap. Give the old one an end date before the new one starts.")


class AssignmentInline(RoleGated, admin.TabularInline):
    view_roles = edit_roles = HR
    model = models.EmployeeAssignment
    fk_name = "employee"
    formset = AssignmentFormSet
    autocomplete_fields = ("position", "manager_override")
    extra = 0
    can_delete = False  # end an assignment with an end date; keep the record

    def get_formset(self, request, obj=None, **kwargs):
        formset = super().get_formset(request, obj, **kwargs)
        formset.scope = officer_scope(request.user)
        return formset


class HistoryInline(RoleGated, admin.TabularInline):
    view_roles = HR
    model = models.EmploymentRecord
    fields = readonly_fields = ("effective_date", "employment_type", "status", "recorded_by", "recorded_at")
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(models.Employee)
class EmployeeAdmin(RoleGated, admin.ModelAdmin):
    view_roles = edit_roles = HR
    form = EmployeeForm
    list_display = ("employee_number", "last_name", "first_name", "employment_type", "status")
    search_fields = ("employee_number", "first_name", "last_name")
    inlines = [AssignmentInline, HistoryInline]

    def get_readonly_fields(self, request, obj=None):
        fixed = ("employee_number", "hire_date") if obj else ()
        if officer_scope(request.user) is not None:
            fixed += ("user",)  # linking a login to a person is for HR Admin
        return fixed

    def get_queryset(self, request):
        people = super().get_queryset(request)
        scope = officer_scope(request.user)
        if scope is None:
            return people
        # See anyone currently working in an assigned branch, including secondary postings.
        here = services.current_assignments().filter(position__branch_id__in=scope)
        return people.filter(pk__in=here.values("employee_id"))

    def has_change_permission(self, request, obj=None):
        if not super().has_change_permission(request, obj):
            return False
        scope = officer_scope(request.user)
        if obj is None or scope is None:
            return True
        # Edit only people whose home branch is theirs.
        home = services.home_assignment(obj)
        return home is not None and home.position.branch_id in scope

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if not change:
            obj.employee_number = obj.employee_number.strip() or services.next_employee_number()
            obj.save()
            models.EmploymentRecord.objects.create(
                employee=obj, employment_type=obj.employment_type, status=obj.status,
                effective_date=obj.hire_date, recorded_by=request.user)
            return
        changed = {"employment_type", "status"} & set(form.changed_data)
        new_type, new_status = obj.employment_type, obj.status
        if changed:
            previous = models.Employee.objects.get(pk=obj.pk)
            obj.employment_type, obj.status = previous.employment_type, previous.status
        obj.save()
        if changed:
            services.change_employment(
                obj, employment_type=new_type, status=new_status,
                effective_date=form.cleaned_data.get("effective_date"), recorded_by=request.user)


@admin.register(models.EmployeeAssignment)
class AssignmentAdmin(StructureAccess, admin.ModelAdmin):
    view_roles = (Role.HR_ADMIN,)  # officers work from the Employee page
    list_display = ("employee", "position", "is_home", "start_date", "end_date")
    autocomplete_fields = ("employee", "position", "manager_override")
