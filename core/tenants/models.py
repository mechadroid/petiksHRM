from django.db import models
from django_tenants.models import DomainMixin, TenantMixin


class Client(TenantMixin):
    """One client of the platform. Each gets its own PostgreSQL schema."""

    name = models.CharField(max_length=150)
    created_on = models.DateField(auto_now_add=True)

    auto_create_schema = True

    def __str__(self):
        return self.name


class Domain(DomainMixin):
    """Web address used to reach a client."""
