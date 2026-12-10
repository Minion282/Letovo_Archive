from django.db import migrations

SQL = """
CREATE FUNCTION research_keep_version() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Submitted versions are immutable';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER research_version_immutable BEFORE UPDATE OR DELETE ON research_workversion
FOR EACH ROW EXECUTE FUNCTION research_keep_version();
"""
REVERSE = """
DROP TRIGGER IF EXISTS research_version_immutable ON research_workversion;
DROP FUNCTION IF EXISTS research_keep_version();
"""

class Migration(migrations.Migration):
    dependencies = [('research','0001_initial')]
    operations = [migrations.RunSQL(SQL,REVERSE)]
