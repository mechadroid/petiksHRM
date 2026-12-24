"""Assigned roles. 'Employee' and 'Supervisor' are not stored: they come from the organisation."""
from django.conf import settings
from django.db import models
from django.db.models import Q

PROTECT = models.PROTECT


class Role(models.TextChoices):
    HR_OFFICER = "hr_officer", "HR Officer"
    HR_ADMIN = "hr_admin", "HR Admin"
    TENANT_ADMIN = "tenant_admin", "Tenant Admin"
    CONFIRMER = "confirmer", "Designated confirmer"
    RELEASER = "releaser", "May release certificates and letters"
    OVERRIDE = "override", "May override after an appeal"


class GrantStatus(models.TextChoices):
    PENDING = "pending", "Waiting for confirmation"
    ACTIVE = "active", "Active"
    REJECTED = "rejected", "Rejected"
    REVOKED = "revoked", "Revoked"


class RoleGrant(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, PROTECT, related_name="role_grants")
    role = models.CharField(max_length=20, choices=Role.choices)
    status = models.CharField(max_length=10, choices=GrantStatus.choices, default=GrantStatus.PENDING)
    branches = models.ManyToManyField("organization.Branch", through="RoleGrantBranch", blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, PROTECT, null=True, related_name="+")
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, PROTECT, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-requested_at"]
        constraints = [models.UniqueConstraint(
            fields=["user", "role"], condition=Q(status__in=["pending", "active"]),
            name="one_live_grant_per_role")]

    def __str__(self):
        return f"{self.user} as {self.get_role_display()}"


class RoleGrantBranch(models.Model):
    grant = models.ForeignKey(RoleGrant, PROTECT)
    branch = models.ForeignKey("organization.Branch", PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["grant", "branch"], name="grant_branch_once")]
