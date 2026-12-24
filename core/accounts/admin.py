from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import AdminUserCreationForm, UserChangeForm
from django.db import connection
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
