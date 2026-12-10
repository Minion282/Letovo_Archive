from django.db import migrations


REMOVE_LIMIT_SQL = """
DROP TRIGGER IF EXISTS archive_division_limit ON archive_division;
DROP FUNCTION IF EXISTS archive_limit_divisions();
"""

# A rollback must never silently remove sections created after the upgrade.
# Lock the table before checking so concurrent inserts cannot cross the old
# limit between the check and installation of its trigger.
RESTORE_LIMIT_SQL = """
LOCK TABLE archive_division IN SHARE ROW EXCLUSIVE MODE;
DO $$
BEGIN
    IF (SELECT count(*) FROM archive_division WHERE NOT is_deleted) > 5 THEN
        RAISE EXCEPTION 'Cannot restore the five-division limit while more than five divisions exist. No divisions have been deleted.';
    END IF;
END;
$$;
CREATE FUNCTION archive_limit_divisions() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT NEW.is_deleted AND (TG_OP = 'INSERT' OR OLD.is_deleted) THEN
        PERFORM id FROM archive_bootstrap WHERE id = 1 FOR UPDATE;
        IF (SELECT count(*) FROM archive_division WHERE NOT is_deleted AND id IS DISTINCT FROM NEW.id) >= 5 THEN
            RAISE EXCEPTION 'An organization may have at most five divisions' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER archive_division_limit BEFORE INSERT OR UPDATE ON archive_division
FOR EACH ROW EXECUTE FUNCTION archive_limit_divisions();
"""


class Migration(migrations.Migration):
    dependencies = [('archive', '0007_letovo_theme')]

    operations = [migrations.RunSQL(REMOVE_LIMIT_SQL, RESTORE_LIMIT_SQL)]
