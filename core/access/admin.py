from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError

from core.organization.models import Branch

from . import services
from .models import GrantStatus, Role, RoleGrant
from .permissions import RoleGated


class GrantForm(forms.ModelForm):
    branches = forms.ModelMultipleChoiceField(Branch.objects.all(), required=False,
                                              help_text="HR Officers only.")

    class Meta:
        model = RoleGrant
        fields = ("user", "role")

    def clean(self):
        data = super().clean()
        user, role = data.get("user"), data.get("role")
        if user and role:
            if user.pk == self.by.pk:
                raise ValidationError("No one can change their own roles.")
            if (role == Role.HR_OFFICER) != bool(data.get("branches")):
                raise ValidationError("Choose branches for an HR Officer, and only for that role.")
            if role in (Role.RELEASER, Role.OVERRIDE) and not RoleGrant.objects.filter(
                    user=user, role__in=[Role.HR_OFFICER, Role.HR_ADMIN], status=GrantStatus.ACTIVE).exists():
                raise ValidationError("This right is only for an HR Officer or HR Admin.")
        return data


@admin.register(RoleGrant)
class RoleGrantAdmin(RoleGated, admin.ModelAdmin):
    view_roles = (Role.TENANT_ADMIN, Role.HR_ADMIN, Role.CONFIRMER)
    edit_roles = (Role.TENANT_ADMIN,)
    form = GrantForm
    list_display = ("user", "role", "status", "branch_names", "requested_by", "decided_by")
    list_filter = ("status", "role")
    actions = ["confirm", "reject", "revoke"]

    def has_change_permission(self, request, obj=None):
        return False  # use the actions, so the rules always apply

    def has_decide_permission(self, request):
        return self._may(request, services.CONFIRMER_ROLES)

    def has_manage_permission(self, request):
        return self._may(request, self.edit_roles)

    def get_queryset(self, request):
        grants = super().get_queryset(request)
        if services.has_role(request.user, Role.TENANT_ADMIN, Role.HR_ADMIN):
            return grants
        return grants.filter(status=GrantStatus.PENDING)  # confirmers see only what awaits them

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        if obj is None:
            form.by = request.user
        return form

    def get_fields(self, request, obj=None):
        if obj is None:
            return ("user", "role", "branches")
        return ("user", "role", "branch_names", "status", "requested_by", "requested_at", "decided_by", "decided_at")

    @admin.display(description="branches")
    def branch_names(self, obj):
        return ", ".join(str(b) for b in obj.branches.all())

    def save_model(self, request, obj, form, change):
        grant = services.request_grant(by=request.user, user=obj.user, role=obj.role,
                                       branches=form.cleaned_data["branches"])
        obj.pk, obj.status = grant.pk, grant.status
        obj._state.adding = False

    def save_related(self, request, form, formsets, change):
        pass  # branches are saved by the service

    def _run(self, request, grants, call):
        for grant in grants:
            try:
                call(grant)
                self.message_user(request, f"Done: {grant}")
            except (ValidationError, PermissionDenied) as error:
                text = " ".join(getattr(error, "messages", [str(error)]))
                self.message_user(request, f"{grant}: {text}", messages.ERROR)

    @admin.action(description="Confirm", permissions=["decide"])
    def confirm(self, request, queryset):
        self._run(request, queryset, lambda g: services.decide_grant(by=request.user, grant=g, approve=True))

    @admin.action(description="Reject", permissions=["decide"])
    def reject(self, request, queryset):
        self._run(request, queryset, lambda g: services.decide_grant(by=request.user, grant=g, approve=False))

    @admin.action(description="Revoke", permissions=["manage"])
    def revoke(self, request, queryset):
        self._run(request, queryset, lambda g: services.revoke_grant(by=request.user, grant=g))
