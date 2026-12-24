"""Organisation and people. These tables exist only in client schemas."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

PROTECT = models.PROTECT


class Company(models.Model):
    name = models.CharField(max_length=200, unique=True)
    registration_number = models.CharField(max_length=60, blank=True)
    address = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "companies"

    def __str__(self):
        return self.name


class Branch(models.Model):
    company = models.ForeignKey(Company, PROTECT, related_name="branches")
    name = models.CharField(max_length=150)
    address = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "branches"
        constraints = [models.UniqueConstraint(fields=["company", "name"], name="branch_name_per_company")]

    def __str__(self):
        return self.name


class Department(models.Model):
    """Company-wide: one department can span several branches."""

    company = models.ForeignKey(Company, PROTECT, related_name="departments")
    name = models.CharField(max_length=150)
    head_position = models.ForeignKey("Position", PROTECT, null=True, blank=True,
                                      related_name="heads_departments")
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "name"], name="department_name_per_company")]

    def __str__(self):
        return self.name

    def clean(self):
        if self.head_position and self.head_position.department.company_id != self.company_id:
            raise ValidationError({"head_position": "The head position belongs to another company."})


class JobTitle(models.Model):
    name = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(Lower("name"), name="job_title_name_ci")]

    def __str__(self):
        return self.name


class Position(models.Model):
    """A specific post, e.g. 'Charge Nurse, Branch A, night ward'."""

    name = models.CharField(max_length=200)
    job_title = models.ForeignKey(JobTitle, PROTECT, related_name="positions")
    department = models.ForeignKey(Department, PROTECT, related_name="positions")
    branch = models.ForeignKey(Branch, PROTECT, related_name="positions")
    reports_to = models.ForeignKey("self", PROTECT, null=True, blank=True, related_name="subordinates")
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["branch", "name"], name="position_name_per_branch")]

    def __str__(self):
        return f"{self.name} ({self.branch})"

    def clean(self):
        if self.branch_id and self.department_id and self.branch.company_id != self.department.company_id:
            raise ValidationError("Branch and department belong to different companies.")
        seen = {self.pk} if self.pk else set()
        above = self.reports_to
        while above is not None:
            if above.pk in seen:
                raise ValidationError({"reports_to": "This creates a reporting loop."})
            seen.add(above.pk)
            above = above.reports_to


class EmploymentType(models.Model):
    name = models.CharField(max_length=80)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(Lower("name"), name="employment_type_name_ci")]

    def __str__(self):
        return self.name


class EmployeeNumberFormat(models.Model):
    """One row per client. The prefix may contain {YYYY} for the current year."""

    prefix = models.CharField(max_length=20, blank=True, default="EMP-")
    digits = models.PositiveSmallIntegerField(default=5)
    next_number = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(pk=1), name="one_number_format")]

    def __str__(self):
        return "Employee number format"


class Status(models.TextChoices):
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspended"
    SEPARATED = "separated", "Separated"


class Employee(models.Model):
    class Sex(models.TextChoices):
        FEMALE = "F", "Female"
        MALE = "M", "Male"

    class CivilStatus(models.TextChoices):
        SINGLE = "single", "Single"
        MARRIED = "married", "Married"
        WIDOWED = "widowed", "Widowed"
        SEPARATED = "separated", "Legally separated"

    employee_number = models.CharField(max_length=40)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, PROTECT, null=True, blank=True,
                                related_name="employee")
    first_name = models.CharField(max_length=100)
    middle_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100)
    suffix = models.CharField(max_length=20, blank=True)
    birth_date = models.DateField(null=True, blank=True)
    sex = models.CharField(max_length=1, choices=Sex.choices, blank=True)
    civil_status = models.CharField(max_length=10, choices=CivilStatus.choices, blank=True)
    hire_date = models.DateField()
    # Current values. Change them only through services.change_employment.
    employment_type = models.ForeignKey(EmploymentType, PROTECT, related_name="employees")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        ordering = ["last_name", "first_name"]
        constraints = [models.UniqueConstraint(Lower("employee_number"), name="employee_number_ci")]

    def __str__(self):
        return f"{self.employee_number} - {self.last_name}, {self.first_name}"

    def delete(self, *args, **kwargs):
        raise ValidationError("Employees are never deleted. Change the status to separated.")


class EmploymentRecord(models.Model):
    """Dated history of employment type and status. Added to, never edited."""

    employee = models.ForeignKey(Employee, PROTECT, related_name="history")
    employment_type = models.ForeignKey(EmploymentType, PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices)
    effective_date = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, PROTECT, null=True, blank=True,
                                    related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["effective_date", "recorded_at", "pk"]

    def __str__(self):
        return f"{self.effective_date}: {self.get_status_display()}, {self.employment_type}"


class EmployeeAssignment(models.Model):
    employee = models.ForeignKey(Employee, PROTECT, related_name="assignments")
    position = models.ForeignKey(Position, PROTECT, related_name="assignments")
    is_home = models.BooleanField("home assignment", default=False)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    manager_override = models.ForeignKey(Employee, PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(end_date__isnull=True) | Q(end_date__gte=F("start_date")),
                                   name="assignment_dates_in_order"),
            models.CheckConstraint(condition=Q(manager_override__isnull=True) | ~Q(manager_override=F("employee")),
                                   name="not_own_manager"),
            models.UniqueConstraint(fields=["employee"], condition=Q(is_home=True, end_date__isnull=True),
                                    name="one_open_home_assignment"),
        ]

    def __str__(self):
        return f"{self.employee} @ {self.position}"

    def validate_constraints(self, exclude=None):
        if getattr(self, "checked_as_a_set", False):
            exclude = set(exclude or ()) | {"employee"}  # skips the one-open-home check only
        super().validate_constraints(exclude=exclude)

    def clean(self):
        if self.manager_override_id and self.manager_override_id == self.employee_id:
            raise ValidationError({"manager_override": "An employee cannot be their own manager."})
        # The Employee page checks all rows together, so a transfer can be saved in one go.
        if getattr(self, "checked_as_a_set", False):
            return
        if not (self.is_home and self.employee_id and self.start_date):
            return
        others = EmployeeAssignment.objects.filter(employee_id=self.employee_id, is_home=True).exclude(pk=self.pk)
        overlapping = others.filter(Q(end_date__isnull=True) | Q(end_date__gte=self.start_date))
        if self.end_date:
            overlapping = overlapping.filter(start_date__lte=self.end_date)
        if overlapping.exists():
            raise ValidationError("These dates overlap another home assignment.")
