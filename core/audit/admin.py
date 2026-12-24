from django.contrib import admin

from core.access import services as access
from core.access.permissions import RoleGated, Role

from .models import AuditEntry


@admin.register(AuditEntry)
class AuditAdmin(RoleGated, admin.ModelAdmin):
    view_roles = (Role.HR_ADMIN, Role.TENANT_ADMIN)
    edit_roles = delete_roles = ()
    list_display = ("at", "actor_label", "action", "model", "object_label")
    list_filter = ("action", "model")
    search_fields = ("actor_label", "object_label")

    def get_queryset(self, request):
        entries = super().get_queryset(request)
        if access.has_role(request.user, Role.HR_ADMIN):
            return entries
        # Tenant Admins see logins and roles, never HR data.
        return entries.filter(model__in=["accounts.user", "access.rolegrant", "access.passwordreset"])

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
