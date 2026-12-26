from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

PROTECT = models.PROTECT
USER = settings.AUTH_USER_MODEL


class LimitBasis(models.TextChoices):
    BALANCE = "balance", "Credits balance"
    PER_REQUEST = "per_request", "Limit per request (per event)"
    PER_YEAR = "per_year", "Limit per calendar year"


class LeaveType(models.Model):
    code = models.SlugField(max_length=20, unique=True)
    name = models.CharField(max_length=100)
    is_paid = models.BooleanField(default=True)
    half_day_allowed = models.BooleanField(default=True)
    count_calendar_days = models.BooleanField(default=False, help_text="Otherwise working days only.")
    requires_document = models.BooleanField(default=False, help_text="Approvers must check it.")
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class LeavePolicy(models.Model):
    class Accrual(models.TextChoices):
        YEARLY = "yearly", "All at once each leave year"
        MONTHLY = "monthly", "One twelfth each month"

    leave_type = models.OneToOneField(LeaveType, PROTECT, related_name="policy")
    limit_basis = models.CharField(max_length=12, choices=LimitBasis.choices, default=LimitBasis.BALANCE)
    days = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True,
                               help_text="Yearly entitlement, or the limit. Blank means no limit.")
    accrual = models.CharField(max_length=8, choices=Accrual.choices, default=Accrual.YEARLY)
    max_times = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Times in employment.")
    max_carry_over = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    cash_convertible = models.BooleanField(default=False)
    min_service_months = models.PositiveSmallIntegerField(default=0)
    sex = models.CharField(max_length=1, blank=True, choices=[("F", "Female"), ("M", "Male")])
    married_only = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = "leave policies"

    def __str__(self):
        return f"Policy: {self.leave_type}"


class LeaveSettings(models.Model):
    class Basis(models.TextChoices):
        CALENDAR = "calendar", "Calendar year"
        ANNIVERSARY = "anniversary", "Work anniversary"

    year_basis = models.CharField(max_length=12, choices=Basis.choices, default=Basis.CALENDAR)

    class Meta:
        verbose_name_plural = "leave settings"
        constraints = [models.CheckConstraint(condition=Q(pk=1), name="one_leave_settings")]

    def __str__(self):
        return "Leave settings"


class WorkCalendar(models.Model):
    name = models.CharField(max_length=100, unique=True)
    monday = models.BooleanField(default=True)
    tuesday = models.BooleanField(default=True)
    wednesday = models.BooleanField(default=True)
    thursday = models.BooleanField(default=True)
    friday = models.BooleanField(default=True)
    saturday = models.BooleanField(default=False)
    sunday = models.BooleanField(default=False)
    is_default = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["is_default"], condition=Q(is_default=True),
                                               name="one_default_calendar")]

    def __str__(self):
        return self.name

    def works_on(self, day):
        return [self.monday, self.tuesday, self.wednesday, self.thursday, self.friday,
                self.saturday, self.sunday][day.weekday()]

    def clean(self):
        if not any([self.monday, self.tuesday, self.wednesday, self.thursday, self.friday,
                    self.saturday, self.sunday]):
            raise ValidationError("Tick at least one working day.")


class BranchCalendar(models.Model):
    branch = models.OneToOneField("organization.Branch", PROTECT, related_name="+")
    calendar = models.ForeignKey(WorkCalendar, PROTECT, related_name="+")

    def __str__(self):
        return f"{self.branch}: {self.calendar}"


class EmployeeSchedule(models.Model):
    """Overrides the branch calendar for one person."""

    employee = models.OneToOneField("organization.Employee", PROTECT, related_name="+")
    calendar = models.ForeignKey(WorkCalendar, PROTECT, related_name="+")

    def __str__(self):
        return f"{self.employee}: {self.calendar}"


class Holiday(models.Model):
    class Kind(models.TextChoices):
        REGULAR = "regular", "Regular holiday"
        SPECIAL = "special", "Special non-working day"

    date = models.DateField()
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.REGULAR)
    branches = models.ManyToManyField("organization.Branch", blank=True, related_name="+",
                                      help_text="Blank means every branch.")

    class Meta:
        ordering = ["date"]
        constraints = [models.UniqueConstraint(fields=["date", "name"], name="holiday_once")]

    def __str__(self):
        return f"{self.date} {self.name}"


class LeaveRequest(models.Model):
    employee = models.ForeignKey("organization.Employee", PROTECT, related_name="+")
    leave_type = models.ForeignKey(LeaveType, PROTECT, related_name="requests")
    start_date = models.DateField()
    end_date = models.DateField()
    reason = models.TextField(blank=True)
    status = models.CharField(max_length=10, default="pending")
    approval_id = models.UUIDField(null=True, blank=True)  # plain ID: the approved module rule
    negative_allowed_by = models.ForeignKey(USER, PROTECT, null=True, blank=True, related_name="+")
    negative_reason = models.TextField(blank=True)
    filed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-filed_at"]
        constraints = [models.CheckConstraint(condition=Q(end_date__gte=models.F("start_date")),
                                              name="leave_dates_in_order")]

    def __str__(self):
        return f"{self.leave_type} {self.start_date} to {self.end_date}: {self.employee}"


class LeaveRequestDay(models.Model):
    request = models.ForeignKey(LeaveRequest, models.CASCADE, related_name="days")  # part of the request
    date = models.DateField()
    amount = models.DecimalField(max_digits=2, decimal_places=1)
    leave_year = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["date"]
        constraints = [models.UniqueConstraint(fields=["request", "date"], name="one_row_per_date")]


class LeaveLedger(models.Model):
    """Every change to credits. A balance is the sum of these. Never edited."""

    employee = models.ForeignKey("organization.Employee", PROTECT, related_name="+")
    leave_type = models.ForeignKey(LeaveType, PROTECT, related_name="+")
    leave_year = models.PositiveSmallIntegerField()
    amount = models.DecimalField(max_digits=6, decimal_places=2)
    kind = models.CharField(max_length=12)
    reason = models.CharField(max_length=250)
    request = models.ForeignKey(LeaveRequest, PROTECT, null=True, blank=True, related_name="ledger")
    posted_by = models.ForeignKey(USER, PROTECT, null=True, blank=True, related_name="+")
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at", "pk"]
        verbose_name_plural = "leave ledger"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Ledger entries are never edited. Post a reversing entry.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Ledger entries are never deleted.")


class LeaveAdjustment(models.Model):
    """A change to credits waiting for a person: manual, or proposed by the system."""

    class Kind(models.TextChoices):
        MANUAL = "adjustment", "Manual adjustment"
        ACCRUAL = "accrual", "Accrual"
        CARRY_OUT = "carry_out", "Carried out of the year"
        CARRY_IN = "carry_in", "Carried into the year"
        CASH_OUT = "cash_out", "To be paid in cash"
        FORFEIT = "forfeit", "Lapsed at year end"

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting"
        POSTED = "posted", "Posted"
        REJECTED = "rejected", "Rejected"

    employee = models.ForeignKey("organization.Employee", PROTECT, related_name="+")
    leave_type = models.ForeignKey(LeaveType, PROTECT, related_name="+")
    leave_year = models.PositiveSmallIntegerField()
    amount = models.DecimalField(max_digits=6, decimal_places=2)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.MANUAL)
    period = models.CharField(max_length=7, blank=True)
    reason = models.CharField(max_length=250)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    made_by = models.ForeignKey(USER, PROTECT, null=True, blank=True, related_name="+")  # null: system
    decided_by = models.ForeignKey(USER, PROTECT, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    made_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-made_at"]
        constraints = [models.UniqueConstraint(
            fields=["employee", "leave_type", "leave_year", "kind", "period"],
            condition=Q(made_by__isnull=True), name="one_proposal_per_period")]

    def __str__(self):
        return f"{self.employee}: {self.amount:+} {self.leave_type} {self.leave_year}"


class LeaveCancellation(models.Model):
    """A request to cancel leave that was already approved."""

    leave = models.ForeignKey(LeaveRequest, PROTECT, related_name="cancellations")
    reason = models.TextField()
    status = models.CharField(max_length=10, default="pending")
    approval_id = models.UUIDField(null=True, blank=True)  # plain ID
    filed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-filed_at"]
        constraints = [models.UniqueConstraint(
            fields=["leave"], condition=Q(status__in=["pending", "returned"]),
            name="one_open_cancellation")]

    def __str__(self):
        return f"Cancel: {self.leave}"
