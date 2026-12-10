from django.db import migrations
from django.utils import timezone


def create_bootstrap(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    Bootstrap = apps.get_model('archive', 'Bootstrap')
    curators = list(User.objects.filter(role='CURATOR')[:2])
    if len(curators) > 1:
        raise RuntimeError('Противоречивое состояние: восстановите резервную копию с единственным куратором.')
    defaults = {'curator_id': curators[0].pk, 'closed_at': timezone.now()} if curators else {}
    Bootstrap.objects.get_or_create(pk=1, defaults=defaults)


BOOTSTRAP_GUARD = '''
CREATE FUNCTION archive_protect_bootstrap() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'The one-time registration record cannot be deleted';
  END IF;
  IF OLD.closed_at IS NOT NULL AND
     (NEW.closed_at IS DISTINCT FROM OLD.closed_at OR NEW.curator_id IS DISTINCT FROM OLD.curator_id OR NEW.id IS DISTINCT FROM OLD.id) THEN
    RAISE EXCEPTION 'The one-time registration closure is permanent';
  END IF;
  IF NEW.curator_id IS NOT NULL AND NOT EXISTS
     (SELECT 1 FROM accounts_user WHERE id = NEW.curator_id AND role = 'CURATOR' AND is_active) THEN
    RAISE EXCEPTION 'The original curator must remain active';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER archive_bootstrap_guard BEFORE UPDATE OR DELETE ON archive_bootstrap
FOR EACH ROW EXECUTE FUNCTION archive_protect_bootstrap();
'''


class Migration(migrations.Migration):
    dependencies = [('archive', '0001_initial')]
    operations = [
        migrations.RunPython(create_bootstrap, migrations.RunPython.noop),
        migrations.RunSQL(BOOTSTRAP_GUARD, 'DROP TRIGGER IF EXISTS archive_bootstrap_guard ON archive_bootstrap; DROP FUNCTION IF EXISTS archive_protect_bootstrap();'),
    ]
