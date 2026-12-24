"""Admin screens decide access by role, not by Django's model permissions."""
from django.db import connection
from django_tenants.utils import get_public_schema_name

from . import services
from .models import Role

__all__ = ["Role", "RoleGated"]


class RoleGated:
    view_roles = ()
    edit_roles = ()
    delete_roles = ()

    def _may(self, request, roles):
        if connection.schema_name == get_public_schema_name():
            return False  # these tables exist only in client schemas
        return bool(roles) and services.has_role(request.user, *roles)

    def has_module_permission(self, request):
        return self._may(request, self.view_roles)

    def has_view_permission(self, request, obj=None):
        return self._may(request, self.view_roles)

    def has_add_permission(self, request, *args):
        return self._may(request, self.edit_roles)

    def has_change_permission(self, request, obj=None):
        return self._may(request, self.edit_roles)

    def has_delete_permission(self, request, obj=None):
        return self._may(request, self.delete_roles)
