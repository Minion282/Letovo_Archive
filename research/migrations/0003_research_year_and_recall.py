from django.db import migrations, models
from django.db.models import Q
from django.utils import timezone


def fill_research_year(apps, schema_editor):
    WorkDraft = apps.get_model('research', 'WorkDraft')
    WorkVersion = apps.get_model('research', 'WorkVersion')
    alias = schema_editor.connection.alias
    current_year = timezone.localdate().year

    def year_for(work, submitted_at=None):
        timestamp = work.published_at or submitted_at
        return timezone.localtime(timestamp).year if timestamp else current_year

    # This migration is the sole controlled update of existing immutable snapshots.
    # PostgreSQL rolls back both the values and trigger state if migration fails.
    schema_editor.execute('ALTER TABLE research_workversion DISABLE TRIGGER research_version_immutable')
    try:
        for version in WorkVersion.objects.using(alias).select_related('work').iterator():
            WorkVersion.objects.using(alias).filter(pk=version.pk).update(research_year=year_for(version.work, version.submitted_at))
    finally:
        schema_editor.execute('ALTER TABLE research_workversion ENABLE TRIGGER research_version_immutable')
    for draft in WorkDraft.objects.using(alias).select_related('work__current_version').iterator():
        submitted_at = draft.work.current_version.submitted_at if draft.work.current_version_id else None
        WorkDraft.objects.using(alias).filter(pk=draft.pk).update(research_year=year_for(draft.work, submitted_at))


class Migration(migrations.Migration):
    dependencies = [('research', '0002_immutable_versions')]
    operations = [
        migrations.AddField(model_name='workdraft', name='research_year', field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='Год работы')),
        migrations.AddField(model_name='workversion', name='research_year', field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='Год работы')),
        migrations.AddConstraint(model_name='workdraft', constraint=models.CheckConstraint(condition=Q(research_year__isnull=True) | Q(research_year__gte=1900, research_year__lte=9999), name='draft_research_year_range')),
        migrations.AddConstraint(model_name='workversion', constraint=models.CheckConstraint(condition=Q(research_year__isnull=True) | Q(research_year__gte=1900, research_year__lte=9999), name='version_research_year_range')),
        migrations.AddConstraint(model_name='workevent', constraint=models.UniqueConstraint(fields=['version'], condition=Q(action='SUBMISSION_RECALLED'), name='one_recall_per_version')),
        migrations.RunPython(fill_research_year, migrations.RunPython.noop),
    ]
