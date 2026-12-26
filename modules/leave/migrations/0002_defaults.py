from django.db import migrations

# code, name, type fields, policy fields
TYPES = [
    ("sil", "Service Incentive Leave", {},
     {"days": 5, "min_service_months": 12, "cash_convertible": True}),
    ("vacation", "Vacation Leave", {}, {"days": 0}),
    ("sick", "Sick Leave", {}, {"days": 0}),
    ("maternity", "Maternity Leave",
     {"half_day_allowed": False, "count_calendar_days": True, "requires_document": True},
     {"limit_basis": "per_request", "days": 105, "sex": "F"}),
    ("paternity", "Paternity Leave", {"requires_document": True},
     {"limit_basis": "per_request", "days": 7, "sex": "M", "married_only": True, "max_times": 4}),
    ("solo-parent", "Solo Parent Leave", {"requires_document": True},
     {"limit_basis": "per_year", "days": 7, "min_service_months": 6}),
    ("vawc", "VAWC Leave", {"requires_document": True},
     {"limit_basis": "per_year", "days": 10, "sex": "F"}),
    ("women-special", "Special Leave for Women",
     {"count_calendar_days": True, "requires_document": True},
     {"limit_basis": "per_request", "days": None, "sex": "F"}),
]

LEDGER = """
CREATE FUNCTION leave_ledger_is_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'the leave ledger is append-only'; END $$;
CREATE TRIGGER leave_ledger_append_only BEFORE UPDATE OR DELETE ON leave_leaveledger
FOR EACH ROW EXECUTE FUNCTION leave_ledger_is_append_only();
"""
UNDO = """DROP TRIGGER leave_ledger_append_only ON leave_leaveledger;
DROP FUNCTION leave_ledger_is_append_only();"""


def add_defaults(apps, schema_editor):
    LeaveType = apps.get_model("leave", "LeaveType")
    Policy = apps.get_model("leave", "LeavePolicy")
    Calendar = apps.get_model("leave", "WorkCalendar")
    for code, name, type_fields, policy_fields in TYPES:
        item, _ = LeaveType.objects.get_or_create(code=code, defaults={"name": name, **type_fields})
        Policy.objects.get_or_create(leave_type=item, defaults=policy_fields)
    Calendar.objects.get_or_create(name="Monday to Friday", defaults={"is_default": True})


class Migration(migrations.Migration):
    dependencies = [("leave", "0001_initial")]
    operations = [migrations.RunSQL(LEDGER, UNDO), migrations.RunPython(add_defaults, migrations.RunPython.noop)]
