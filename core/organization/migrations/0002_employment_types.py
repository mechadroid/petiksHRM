from django.db import migrations

TYPES = ["Probationary", "Regular", "Project-based", "Seasonal", "Casual", "Fixed-term"]


def add_types(apps, schema_editor):
    model = apps.get_model("organization", "EmploymentType")
    for name in TYPES:
        model.objects.get_or_create(name=name)


class Migration(migrations.Migration):
    dependencies = [("organization", "0001_initial")]
    operations = [migrations.RunPython(add_types, migrations.RunPython.noop)]
