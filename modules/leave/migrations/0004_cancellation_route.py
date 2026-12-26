from django.db import migrations


def add_route(apps, schema_editor):
    Workflow = apps.get_model("approvals", "Workflow")
    Step = apps.get_model("approvals", "WorkflowStep")
    flow, created = Workflow.objects.get_or_create(
        request_type="leave_cancel", version=1, defaults={"is_active": True})
    if created:
        Step.objects.create(workflow=flow, level=1, rule="line_manager")


class Migration(migrations.Migration):
    dependencies = [("leave", "0003_cancellation"), ("approvals", "0002_log_append_only")]
    operations = [migrations.RunPython(add_route, migrations.RunPython.noop)]
