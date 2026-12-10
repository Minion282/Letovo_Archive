from django.db import migrations

SQL = """
CREATE FUNCTION accounts_guard_curator() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.role = 'CURATOR' THEN
            RAISE EXCEPTION 'The original curator cannot be deleted';
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.role = 'CURATOR' AND (NEW.role <> 'CURATOR' OR NOT NEW.is_active) THEN
        RAISE EXCEPTION 'The original curator cannot be changed or deactivated';
    END IF;
    IF OLD.role <> 'CURATOR' AND NEW.role = 'CURATOR' THEN
        RAISE EXCEPTION 'The curator role cannot be assigned';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER accounts_curator_immutable BEFORE UPDATE OR DELETE ON accounts_user
FOR EACH ROW EXECUTE FUNCTION accounts_guard_curator();
"""
REVERSE = """
DROP TRIGGER IF EXISTS accounts_curator_immutable ON accounts_user;
DROP FUNCTION IF EXISTS accounts_guard_curator();
"""


class Migration(migrations.Migration):
    dependencies = [('accounts', '0001_initial')]
    operations = [migrations.RunSQL(SQL, REVERSE)]
