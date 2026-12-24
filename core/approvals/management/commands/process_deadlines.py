from django.core.management.base import BaseCommand
from django_tenants.utils import get_public_schema_name, schema_context

from core.approvals import services
from core.tenants.models import Client


class Command(BaseCommand):
    help = "Escalate overdue approvals in every client. Schedule it, for example hourly."

    def handle(self, *args, **options):
        for client in Client.objects.exclude(schema_name=get_public_schema_name()):
            with schema_context(client.schema_name):
                self.stdout.write(f"{client.schema_name}: {services.process_deadlines()} escalated")
