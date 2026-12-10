from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('accounts', '0003_assignmentevent_division_membership'), ('archive', '0005_archive_options_and_readable_codes')]
    operations = [
        migrations.AddField(model_name='membership', name='planned_section', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='planned_memberships', to='archive.section', verbose_name='Планируемая категория')),
        migrations.AddField(model_name='membership', name='planned_topic', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='planned_memberships', to='archive.topic', verbose_name='Планируемая тема')),
    ]
