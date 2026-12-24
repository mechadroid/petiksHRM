"""The only place roles are granted, confirmed or revoked."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import GrantStatus, Role, RoleGrant, RoleGrantBranch

NEEDS_CONFIRMATION = {Role.HR_OFFICER, Role.HR_ADMIN, Role.CONFIRMER, Role.RELEASER, Role.OVERRIDE}
CONFIRMER_ROLES = (Role.HR_ADMIN, Role.CONFIRMER)


def has_role(user, *roles):
    """Active roles only. A superuser counts as holding every role."""
    if not (user and user.is_authenticated and user.is_active):
        return False
    if user.is_superuser:
        return True
    return RoleGrant.objects.filter(user=user, role__in=roles, status=GrantStatus.ACTIVE).exists()


def officer_branch_ids(user):
    return set(RoleGrantBranch.objects.filter(
        grant__user=user, grant__role=Role.HR_OFFICER, grant__status=GrantStatus.ACTIVE,
    ).values_list("branch_id", flat=True))


def sync_staff_flag(user):
    """Only people holding a role may open the admin screens."""
    wanted = user.is_superuser or RoleGrant.objects.filter(user=user, status=GrantStatus.ACTIVE).exists()
    if user.is_staff != wanted:
        user.is_staff = wanted
        user.save(update_fields=["is_staff"])


@transaction.atomic
def request_grant(*, by, user, role, branches=()):
    if not has_role(by, Role.TENANT_ADMIN):
        raise PermissionDenied("Only a Tenant Admin manages roles.")
    if by.pk == user.pk:
        raise ValidationError("No one can change their own roles.")
    branches = list(branches)
    if role == Role.HR_OFFICER and not branches:
        raise ValidationError("Choose at least one branch for an HR Officer.")
    if role != Role.HR_OFFICER and branches:
        raise ValidationError("Branches apply to HR Officers only.")
    if role in (Role.RELEASER, Role.OVERRIDE) and not RoleGrant.objects.filter(
            user=user, role__in=[Role.HR_OFFICER, Role.HR_ADMIN], status=GrantStatus.ACTIVE).exists():
        raise ValidationError("This right is only for an HR Officer or HR Admin.")
    if RoleGrant.objects.filter(user=user, role=role,
                                status__in=[GrantStatus.PENDING, GrantStatus.ACTIVE]).exists():
        raise ValidationError("That role is already active or waiting.")
    status = GrantStatus.PENDING if role in NEEDS_CONFIRMATION else GrantStatus.ACTIVE
    grant = RoleGrant.objects.create(user=user, role=role, status=status, requested_by=by)
    for branch in branches:
        RoleGrantBranch.objects.create(grant=grant, branch=branch)
    sync_staff_flag(user)
    return grant


@transaction.atomic
def decide_grant(*, by, grant, approve):
    grant = RoleGrant.objects.select_for_update().get(pk=grant.pk)
    if not has_role(by, *CONFIRMER_ROLES):
        raise PermissionDenied("Only an HR Admin or designated confirmer may decide this.")
    if by.pk in (grant.user_id, grant.requested_by_id):
        raise ValidationError("A second person must decide: not the requester or the person receiving it.")
    if grant.status != GrantStatus.PENDING:
        raise ValidationError("This request has already been decided.")
    grant.status = GrantStatus.ACTIVE if approve else GrantStatus.REJECTED
    grant.decided_by, grant.decided_at = by, timezone.now()
    grant.save()
    sync_staff_flag(grant.user)
    return grant


@transaction.atomic
def revoke_grant(*, by, grant):
    grant = RoleGrant.objects.select_for_update().get(pk=grant.pk)
    if not has_role(by, Role.TENANT_ADMIN):
        raise PermissionDenied("Only a Tenant Admin manages roles.")
    if by.pk == grant.user_id:
        raise ValidationError("No one can change their own roles.")
    if grant.status not in (GrantStatus.PENDING, GrantStatus.ACTIVE):
        raise ValidationError("There is nothing to revoke.")
    grant.status = GrantStatus.REVOKED
    grant.decided_by, grant.decided_at = by, timezone.now()
    grant.save()
    sync_staff_flag(grant.user)
    return grant
