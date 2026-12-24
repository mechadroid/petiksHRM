from django.contrib import admin
from django.db import connection
from django_tenants.utils import get_public_schema_name

from .models import Client, Domain


class PublicSchemaOnly:
    """Hide platform data from client sites, even from client superusers."""

    def _public(self):
        return connection.schema_name == get_public_schema_name()

    def has_module_permission(self, request):
        return self._public() and super().has_module_permission(request)

    def has_view_permission(self, request, obj=None):
        return self._public() and super().has_view_permission(request, obj)

    def has_add_permission(self, request):
        return self._public() and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return self._public() and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return self._public() and super().has_delete_permission(request, obj)


@admin.register(Client)
class ClientAdmin(PublicSchemaOnly, admin.ModelAdmin):
    list_display = ("name", "schema_name", "created_on")


@admin.register(Domain)
class DomainAdmin(PublicSchemaOnly, admin.ModelAdmin):
    list_display = ("domain", "tenant", "is_primary")
