from django.db import migrations, models


def merge_descriptions(apps, schema_editor):
    Settings = apps.get_model('archive', 'ArchiveSettings')
    for config in Settings.objects.all():
        pieces = []
        for value in (config.description, config.about):
            value = (value or '').strip()
            if value and not any(value in existing for existing in pieces):
                pieces = [existing for existing in pieces if existing not in value]
                pieces.append(value)
        organization = (config.organization or '').strip()
        if organization and organization != config.name.strip() and not any(organization in value for value in pieces):
            pieces.append('Организация: ' + organization)
        config.description = '\n\n'.join(pieces)
        config.save(update_fields=['description'])


class Migration(migrations.Migration):
    dependencies = [('archive', '0004_division_hierarchy')]
    operations = [
        migrations.AlterField(model_name='archivesettings', name='description', field=models.TextField('Описание', max_length=15000)),
        migrations.AlterField(model_name='archivesettings', name='organization', field=models.CharField('Образовательная организация', max_length=180, blank=True)),
        migrations.AlterField(model_name='archivesettings', name='about', field=models.TextField('Об архиве', max_length=15000, blank=True)),
        migrations.AddField(model_name='archivesettings', name='allow_card_images', field=models.BooleanField('Показывать фотографии в карточках работ', default=True)),
        migrations.AddField(model_name='archivesettings', name='encrypted_registration_code', field=models.TextField(blank=True, default='', editable=False)),
        migrations.AddField(model_name='division', name='encrypted_registration_code', field=models.TextField(blank=True, default='', editable=False)),
        migrations.AddField(model_name='division', name='uses_topics', field=models.BooleanField('Использовать темы внутри категорий', default=True)),
        migrations.RunPython(merge_descriptions, migrations.RunPython.noop),
    ]
