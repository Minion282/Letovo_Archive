"""Keep imported file-only works usable; new works require their main text."""
from django.db import migrations, models
from django.db.models import Q


def preserve_file_only_works(apps, schema_editor):
    Work = apps.get_model('research', 'Work')
    empty = {'type': 'doc', 'content': []}
    Work.objects.filter(
        Q(draft__isnull=True) | Q(draft__body={}) | Q(draft__body=empty),
        Q(current_version__isnull=True) | Q(current_version__body={}) | Q(current_version__body=empty),
    ).update(legacy_file_only=True)


class Migration(migrations.Migration):
    dependencies = [('research', '0004_division_and_documents')]
    operations = [
        migrations.AddField(model_name='work', name='legacy_file_only', field=models.BooleanField(default=False, editable=False)),
        migrations.RunPython(preserve_file_only_works, migrations.RunPython.noop),
    ]
