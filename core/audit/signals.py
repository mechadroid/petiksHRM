from django.apps import apps
from django.db import connection
from django.db.models.signals import post_delete, post_save, pre_save
from django_tenants.utils import get_public_schema_name

from .context import current_actor

AUDITED = [
    "accounts.User", "access.RoleGrant", "access.PasswordReset",
    "organization.Company", "organization.Branch", "organization.Department",
    "organization.JobTitle", "organization.Position", "organization.EmploymentType",
    "organization.EmployeeNumberFormat", "organization.Employee",
    "organization.EmploymentRecord", "organization.EmployeeAssignment",
    "approvals.Workflow", "approvals.WorkflowStep",
]
SKIP = {"last_login"}


def _in_platform():
    return connection.schema_name == get_public_schema_name()


def _values(obj):
    return {f.attname: getattr(obj, f.attname) for f in obj._meta.concrete_fields if f.attname not in SKIP}


def _plain(value):
    return value if value is None or isinstance(value, (bool, int, str)) else str(value)


def _write(instance, action, changes):
    from .models import AuditEntry

    actor, label = current_actor()
    # A platform login does not exist in this client's user table.
    AuditEntry.objects.create(
        actor=actor, actor_label=label, action=action, model=instance._meta.label_lower,
        object_id=str(instance.pk), object_label=str(instance)[:250], changes=changes)


def remember(sender, instance, raw=False, **kwargs):
    if raw or _in_platform():
        return
    old = sender._default_manager.filter(pk=instance.pk).first() if instance.pk else None
    instance._audit_old = _values(old) if old else None


def saved(sender, instance, created, raw=False, **kwargs):
    if raw or _in_platform():
        return
    old = getattr(instance, "_audit_old", None) or {}
    changes = {}
    for name, value in _values(instance).items():
        before = old.get(name)
        if before != value and not (created and value in (None, "")):
            changes[name] = "changed" if name == "password" else [_plain(before), _plain(value)]
    if changes:
        _write(instance, "create" if created else "update", changes)


def deleted(sender, instance, **kwargs):
    if not _in_platform():
        _write(instance, "delete", {k: [_plain(v), None] for k, v in _values(instance).items() if k != "password"})


def watch(label):
    """Modules call this to have a table audited."""
    model = apps.get_model(label)
    pre_save.connect(remember, sender=model, dispatch_uid=f"audit-pre-{label}")
    post_save.connect(saved, sender=model, dispatch_uid=f"audit-post-{label}")
    post_delete.connect(deleted, sender=model, dispatch_uid=f"audit-del-{label}")


def connect():
    for label in AUDITED:
        watch(label)
