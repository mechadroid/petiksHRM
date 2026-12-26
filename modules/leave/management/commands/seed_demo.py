"""Two demo people to try the screens with. Development only."""
import datetime as dt
import secrets
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django_tenants.utils import get_public_schema_name, schema_context

from core.accounts.models import User
from core.approvals.models import Rule, Workflow
from core.organization import models as org_models
from core.organization import services as org
from core.tenants.models import Client
from modules.leave import models as lm
from modules.leave import services as leave

PEOPLE = (("demo.boss", "Bea", "Supervisor", "DEMO-001"), ("demo.staff", "Sam", "Staff", "DEMO-002"))


class Command(BaseCommand):
    help = "Create a demo supervisor and employee in one client (DEBUG only)."

    def add_arguments(self, parser):
        parser.add_argument("--schema", required=True)

    def handle(self, *args, schema, **options):
        if not settings.DEBUG:
            raise CommandError("Demo data is for development only.")
        if schema == get_public_schema_name() or not Client.objects.filter(schema_name=schema).exists():
            raise CommandError(f"No client with schema '{schema}'.")
        with schema_context(schema), transaction.atomic():
            passwords = self._seed()
        self.stdout.write("Demo logins (running this again gives new passwords):")
        for login_id, password in passwords:
            self.stdout.write(f"  {login_id}   {password}")

    def _seed(self):
        company, _ = org_models.Company.objects.get_or_create(name="Demo Company")
        branch, _ = org_models.Branch.objects.get_or_create(company=company, name="Demo Branch")
        dept, _ = org_models.Department.objects.get_or_create(company=company, name="Demo Department")
        title = (org_models.JobTitle.objects.filter(name__iexact="Demo Job").first()
                 or org_models.JobTitle.objects.create(name="Demo Job"))
        common = {"job_title": title, "department": dept}
        lead, _ = org_models.Position.objects.get_or_create(
            branch=branch, name="Demo Lead", defaults=common)
        member, _ = org_models.Position.objects.get_or_create(
            branch=branch, name="Demo Member", defaults={**common, "reports_to": lead})
        regular = org_models.EmploymentType.objects.get(name="Regular")
        hired = dt.date(timezone.localdate().year - 2, 1, 6)

        passwords = []
        for (login_id, first, last, number), post in zip(PEOPLE, (lead, member)):
            password = secrets.token_urlsafe(9)
            user = User.objects.filter(login_id__iexact=login_id).first()
            if user is None:
                user = User.objects.create_user(login_id, password)
                employee = org.create_employee(
                    first_name=first, last_name=last, hire_date=hired, user=user,
                    employee_number=number, employment_type=regular)
                org_models.EmployeeAssignment.objects.create(
                    employee=employee, position=post, is_home=True, start_date=hired)
            else:
                user.set_password(password)
                user.save(update_fields=["password"])
            passwords.append((login_id, password))

        if not Workflow.objects.filter(request_type="leave", is_active=True).exists():
            last = Workflow.objects.filter(request_type="leave").order_by("-version").first()
            flow = Workflow.objects.create(
                request_type="leave", version=last.version + 1 if last else 1, is_active=True)
            flow.steps.create(level=1, rule=Rule.LINE_MANAGER)
            self.stdout.write("Added a leave approval route: line manager.")

        staff = org_models.Employee.objects.get(user__login_id__iexact="demo.staff")
        vacation = lm.LeaveType.objects.get(code="vacation")
        year = leave.leave_year(staff, timezone.localdate())
        for when in (year, year + 1):
            if not lm.LeaveLedger.objects.filter(employee=staff, leave_type=vacation, leave_year=when).exists():
                lm.LeaveLedger.objects.create(
                    employee=staff, leave_type=vacation, leave_year=when, amount=Decimal("10"),
                    kind="adjustment", reason="Demo data")
        return passwords
