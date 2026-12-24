"""The public interface of Core. Modules call these instead of writing to Core tables."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import (Employee, EmployeeAssignment, EmployeeNumberFormat,
                     EmploymentRecord, Status)


def next_employee_number():
    with transaction.atomic():
        EmployeeNumberFormat.objects.get_or_create(pk=1)
        fmt = EmployeeNumberFormat.objects.select_for_update().get(pk=1)
        prefix = fmt.prefix.replace("{YYYY}", str(timezone.localdate().year))
        while True:
            number = f"{prefix}{fmt.next_number:0{fmt.digits}d}"
            fmt.next_number += 1
            # Skip numbers already typed in by HR, e.g. migrated ones.
            if not Employee.objects.filter(employee_number__iexact=number).exists():
                break
        fmt.save(update_fields=["next_number"])
        return number


@transaction.atomic
def create_employee(*, recorded_by=None, employee_number="", **fields):
    employee = Employee(employee_number=employee_number.strip() or next_employee_number(), **fields)
    employee.full_clean()
    employee.save()
    EmploymentRecord.objects.create(
        employee=employee, employment_type=employee.employment_type, status=employee.status,
        effective_date=employee.hire_date, recorded_by=recorded_by)
    return employee


@transaction.atomic
def change_employment(employee, *, employment_type=None, status=None, effective_date=None, recorded_by=None):
    employee = Employee.objects.select_for_update().get(pk=employee.pk)
    effective_date = effective_date or timezone.localdate()
    if effective_date > timezone.localdate():
        raise ValidationError("Future-dated changes are not supported yet.")
    if effective_date < employee.hire_date:
        raise ValidationError("The change is dated before the hire date.")
    latest = employee.history.last()
    if latest and effective_date < latest.effective_date:
        raise ValidationError(f"Date it {latest.effective_date} or later; history is not rewritten.")
    employee.employment_type = employment_type or employee.employment_type
    employee.status = status or employee.status
    employee.full_clean()
    employee.save()
    EmploymentRecord.objects.create(
        employee=employee, employment_type=employee.employment_type, status=employee.status,
        effective_date=effective_date, recorded_by=recorded_by)
    return employee


def employment_on(employee, date):
    """The type and status in force on a date, or None if not yet hired."""
    return employee.history.filter(effective_date__lte=date).last()


def current_assignments(on_date=None):
    day = on_date or timezone.localdate()
    return EmployeeAssignment.objects.filter(
        Q(end_date__isnull=True) | Q(end_date__gte=day), start_date__lte=day)


def home_assignment(employee, on_date=None):
    return current_assignments(on_date).filter(employee=employee, is_home=True).select_related("position").first()


def line_managers(employee, on_date=None):
    """Direct managers per the home assignment. Empty if there is no one.

    Skipping vacant levels is an approval rule, so it is not done here.
    """
    home = home_assignment(employee, on_date)
    if home is None:
        return []
    if home.manager_override_id:
        manager = home.manager_override
        return [manager] if manager.status == Status.ACTIVE else []
    if home.position.reports_to_id is None:
        return []
    holders = current_assignments(on_date).filter(position_id=home.position.reports_to_id)
    return list(Employee.objects.filter(pk__in=holders.values("employee_id"), status=Status.ACTIVE)
                .exclude(pk=employee.pk))
