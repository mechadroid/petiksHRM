from django.core.management.base import BaseCommand, CommandError
from django.utils.crypto import get_random_string
from django_tenants.utils import get_public_schema_name, schema_context

from core.accounts.models import User
from core.audit.context import reset_actor, set_actor
from core.tenants.models import Client


class Command(BaseCommand):
    help = "Platform fallback for a client with nobody able to confirm a reset."

    def add_arguments(self, parser):
        parser.add_argument("--schema", required=True)
        parser.add_argument("--login", required=True)
        parser.add_argument("--by", required=True, help="your name, for the audit log")

    def handle(self, *args, schema, login, by, **options):
        if schema == get_public_schema_name() or not Client.objects.filter(schema_name=schema).exists():
            raise CommandError("No such client.")
        with schema_context(schema):
            user = User.objects.filter(login_id__iexact=login).first()
            if user is None:
                raise CommandError("No such login.")
            password = get_random_string(16)
            token = set_actor(label=f"platform: {by}")
            try:
                user.set_password(password)
                user.must_change_password = True
                user.save()
            finally:
                reset_actor(token)
        self.stdout.write(f"{user.login_id}: temporary password {password}")
