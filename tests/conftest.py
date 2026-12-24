import pytest
from django.db import connection
from django_tenants.utils import get_public_schema_name

from core.tenants.models import Client, Domain

def make_tenant(schema, host):
    tenant = Client.objects.create(schema_name=schema, name=schema.title())
    Domain.objects.create(domain=host, tenant=tenant, is_primary=True)
    return tenant


@pytest.fixture
def two_clients(settings):
    settings.ALLOWED_HOSTS = [".localhost", "localhost"]
    connection.set_schema_to_public()  # a previous request may have switched it
    public = Client(schema_name=get_public_schema_name(), name="Platform")
    public.save()
    Domain.objects.create(domain="localhost", tenant=public, is_primary=True)
    tenants = [make_tenant("acme", "acme.localhost"), make_tenant("beta", "beta.localhost")]
    yield tenants
    connection.set_schema_to_public()
    for tenant in tenants:
        tenant.delete(force_drop=True)
