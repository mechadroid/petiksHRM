import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

PROTECT = models.PROTECT
USER = settings.AUTH_USER_MODEL


class Rule(models.TextChoices):
    LINE_MANAGER = "line_manager", "Line manager"
    DEPARTMENT_HEAD = "department_head", "Department head"
    HR_OFFICER = "hr_officer", "HR Officer of the home branch"
    HR_ADMIN = "hr_admin", "HR Admin"
    HR_FALLBACK = "hr_fallback", "HR (backstop)"


class Mode(models.TextChoices):
    ANY = "any", "Any one approver"
    ALL = "all", "All approvers"


class Status(models.TextChoices):
    PENDING = "pending", "Pending"
    RETURNED = "returned", "Returned"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    CANCELLED = "cancelled", "Cancelled"


class StepStatus(models.TextChoices):
    WAITING = "waiting", "Waiting"
    PENDING = "pending", "Pending"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    RETURNED = "returned", "Returned"
    SKIPPED = "skipped", "Skipped"
    TIMED_OUT = "timed_out", "Timed out"


class Workflow(models.Model):
    request_type = models.CharField(max_length=50)
    version = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["request_type", "version"], name="workflow_version_once"),
            models.UniqueConstraint(fields=["request_type"], condition=Q(is_active=True),
                                    name="one_active_workflow"),
        ]

    def __str__(self):
        return f"{self.request_type} v{self.version}"


class WorkflowStep(models.Model):
    workflow = models.ForeignKey(Workflow, PROTECT, related_name="steps")
    level = models.PositiveSmallIntegerField()
    rule = models.CharField(max_length=20, choices=[c for c in Rule.choices if c[0] != Rule.HR_FALLBACK])
    mode = models.CharField(max_length=3, choices=Mode.choices, default=Mode.ANY)
    deadline_days = models.PositiveSmallIntegerField("deadline (working days)", default=3)

    class Meta:
        ordering = ["level"]
        constraints = [models.UniqueConstraint(fields=["workflow", "level"], name="one_step_per_level")]

    def __str__(self):
        return f"{self.level}. {self.get_rule_display()}"


class ApprovalRequest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workflow = models.ForeignKey(Workflow, PROTECT, related_name="requests")
    requester = models.ForeignKey("organization.Employee", PROTECT, related_name="+")
    request_type = models.CharField(max_length=50)
    source_id = models.CharField(max_length=64)  # the module's own record: a plain ID on purpose
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    round = models.PositiveSmallIntegerField(default=1)
    needed_by = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    appeal_deadline = models.DateTimeField(null=True, blank=True)
    appealed_at = models.DateTimeField(null=True, blank=True)
    appeal_closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["request_type", "source_id"], name="one_approval_per_record")]

    def __str__(self):
        return f"{self.request_type} by {self.requester} ({self.get_status_display()})"


class RequestStep(models.Model):
    """A workflow step as it applies to one request. Copied at submission."""

    request = models.ForeignKey(ApprovalRequest, PROTECT, related_name="steps")
    round = models.PositiveSmallIntegerField(default=1)
    level = models.PositiveSmallIntegerField()
    rule = models.CharField(max_length=20, choices=Rule.choices)
    mode = models.CharField(max_length=3, choices=Mode.choices)
    deadline_days = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=10, choices=StepStatus.choices, default=StepStatus.WAITING)
    due_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["round", "level"]
        constraints = [models.UniqueConstraint(fields=["request", "round", "level"], name="one_level_per_round")]


class StepApprover(models.Model):
    step = models.ForeignKey(RequestStep, PROTECT, related_name="approvers")
    user = models.ForeignKey(USER, PROTECT, related_name="+")
    decision = models.CharField(max_length=10, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["step", "user"], name="approver_once_per_step")]


class ApprovalLog(models.Model):
    request = models.ForeignKey(ApprovalRequest, PROTECT, related_name="log")
    at = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(USER, PROTECT, null=True, related_name="+")  # null: the system
    action = models.CharField(max_length=20)
    level = models.PositiveSmallIntegerField(null=True)
    reason = models.TextField(blank=True)

    class Meta:
        ordering = ["at", "pk"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("The approval log cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("The approval log cannot be deleted.")
