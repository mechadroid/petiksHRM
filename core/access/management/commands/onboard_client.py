from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.crypto import get_random_string
from django_tenants.utils import get_public_schema_name, schema_context

from core.access import services
from core.access.models import GrantStatus, Role, RoleGrant
from core.accounts.models import User
from core.audit.context import reset_actor, set_actor
from core.tenants.models import Client


class Command(BaseCommand):
    help = "Create a new client's first Tenant Admin and first HR Admin. Works once per client."

    def add_arguments(self, parser):
        parser.add_argument("--schema", required=True)
        parser.add_argument("--tenant-admin", required=True, help="login ID")
        parser.add_argument("--hr-admin", required=True, help="login ID")
        parser.add_argument("--by", required=True, help="your name, for the audit log")

    def handle(self, *args, schema, tenant_admin, hr_admin, by, **options):
        if schema == get_public_schema_name() or not Client.objects.filter(schema_name=schema).exists():
            raise CommandError("No such client.")
        if tenant_admin.lower() == hr_admin.lower():
            raise CommandError("Use two different people, or nothing could ever be confirmed.")
        passwords = []
        with schema_context(schema), transaction.atomic():
            if RoleGrant.objects.filter(role__in=[Role.TENANT_ADMIN, Role.HR_ADMIN],
                                        status=GrantStatus.ACTIVE).exists():
                raise CommandError("This client is already onboarded.")
            token = set_actor(label=f"platform: {by}")
            try:
                for login_id, role in ((tenant_admin, Role.TENANT_ADMIN), (hr_admin, Role.HR_ADMIN)):
                    user = User.objects.filter(login_id__iexact=login_id).first()
                    if user is None:
                        password = get_random_string(16)
                        user = User.objects.create_user(login_id, password, must_change_password=True)
                        passwords.append((login_id, password))
                    RoleGrant.objects.create(user=user, role=role, status=GrantStatus.ACTIVE)
                    services.sync_staff_flag(user)
            finally:
                reset_actor(token)
        for login_id, password in passwords:
            self.stdout.write(f"{login_id}: temporary password {password}")
        self.stdout.write("Shown once. Each person should change it after signing in.")
