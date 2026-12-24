from django.db import migrations

SQL = """
CREATE FUNCTION approval_log_is_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'the approval log is append-only'; END $$;
CREATE TRIGGER approval_log_append_only BEFORE UPDATE OR DELETE ON approvals_approvallog
FOR EACH ROW EXECUTE FUNCTION approval_log_is_append_only();
"""
UNDO = """DROP TRIGGER approval_log_append_only ON approvals_approvallog;
DROP FUNCTION approval_log_is_append_only();"""


class Migration(migrations.Migration):
    dependencies = [("approvals", "0001_initial")]
    operations = [migrations.RunSQL(SQL, UNDO)]
