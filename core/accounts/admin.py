from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import AdminUserCreationForm, UserChangeForm
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.shortcuts import redirect
from django_tenants.utils import get_public_schema_name

from core.access import services as access
from core.access.models import Role

from .models import User


class CreateForm(AdminUserCreationForm):
    class Meta:
        model = User
        fields = ("login_id",)


class ChangeForm(UserChangeForm):
    class Meta:
        model = User
        fields = "__all__"


@admin.register(User)
class AccountAdmin(UserAdmin):
    form = ChangeForm
    add_form = CreateForm
    ordering = ("login_id",)
    list_display = ("login_id", "email", "is_active", "is_staff")
    search_fields = ("login_id", "email", "mobile")
    readonly_fields = ("last_login", "date_joined")
    fieldsets = (
        (None, {"fields": ("login_id", "password")}),
        ("Contact", {"fields": ("email", "mobile")}),
        ("Access", {"fields": ("is_active", "is_staff", "is_superuser",
                               "must_change_password", "groups", "user_permissions")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (None, {"fields": ("login_id", "usable_password", "password1", "password2")}),
    )

    # On a client site a Tenant Admin manages logins. On the platform, superusers do.
    def _manages_logins(self, request):
        if connection.schema_name == get_public_schema_name():
            return request.user.is_active and request.user.is_superuser
        return access.has_role(request.user, Role.TENANT_ADMIN)

    def has_module_permission(self, request):
        return self._manages_logins(request)

    def has_view_permission(self, request, obj=None):
        return self._manages_logins(request)

    def has_add_permission(self, request):
        return self._manages_logins(request)

    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.is_superuser and not request.user.is_superuser:
            return False
        return self._manages_logins(request)

    def has_delete_permission(self, request, obj=None):
        return False  # accounts are deactivated, never deleted

    def get_fieldsets(self, request, obj=None):
        if obj is None or request.user.is_superuser:
            return super().get_fieldsets(request, obj)
        # No superuser, staff, group or permission switches for anyone else.
        return (
            (None, {"fields": ("login_id", "password")}),
            ("Contact", {"fields": ("email", "mobile")}),
            ("Access", {"fields": ("is_active", "must_change_password")}),
            ("Dates", {"fields": ("last_login", "date_joined")}),
        )

    # Passwords of HR accounts need a second person.
    actions = ["ask_for_reset"]

    def _protected(self, request, user):
        return (user is not None and not request.user.is_superuser
                and connection.schema_name != get_public_schema_name()
                and access.is_hr_account(user))

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if self._protected(request, obj):
            fields = (*fields, "must_change_password")
        return fields

    def user_change_password(self, request, id, form_url=""):
        user = self.get_object(request, id)
        if user is None or not self.has_change_permission(request, user):
            raise PermissionDenied
        if self._protected(request, user):
            self.message_user(
                request, "This is an HR account. Use the action 'Ask for a password reset'; "
                "a second person must confirm it.", messages.ERROR)
            return redirect("admin:accounts_user_changelist")
        before = user.password
        response = super().user_change_password(request, id, form_url)
        user.refresh_from_db()
        if user.password != before and user.pk != request.user.pk:
            user.must_change_password = True
            user.save(update_fields=["must_change_password"])
        return response

    def has_reset_permission(self, request):
        return (connection.schema_name != get_public_schema_name()
                and access.has_role(request.user, Role.TENANT_ADMIN))

    @admin.action(description="Ask for a password reset (HR accounts)", permissions=["reset"])
    def ask_for_reset(self, request, queryset):
        for user in queryset:
            try:
                access.request_password_reset(by=request.user, user=user)
                self.message_user(request, f"Waiting for confirmation: {user}")
            except (ValidationError, PermissionDenied) as error:
                text = " ".join(getattr(error, "messages", [str(error)]))
                self.message_user(request, f"{user}: {text}", messages.ERROR)
