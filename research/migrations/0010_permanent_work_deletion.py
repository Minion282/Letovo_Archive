from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('research', '0009_work_likes')]
    operations = [
        migrations.CreateModel(name='DeletedWorkIdentity', fields=[
            ('id', models.UUIDField(primary_key=True, editable=False, serialize=False)),
            ('deleted_at', models.DateTimeField(auto_now_add=True)),
        ]),
        migrations.RunSQL('''
CREATE OR REPLACE FUNCTION research_keep_version() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND NOT EXISTS (
        SELECT 1 FROM research_work WHERE id = OLD.work_id
    ) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'Submitted versions are immutable';
END;
$$ LANGUAGE plpgsql;
CREATE OR REPLACE FUNCTION research_keep_review() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND EXISTS (
        SELECT 1 FROM research_workversion v WHERE v.id = OLD.version_id
        AND NOT EXISTS (SELECT 1 FROM research_work w WHERE w.id = v.work_id)
    ) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'Reviewed document copies are immutable';
END;
$$ LANGUAGE plpgsql;
''', '''
CREATE OR REPLACE FUNCTION research_keep_version() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Submitted versions are immutable';
END;
$$ LANGUAGE plpgsql;
CREATE OR REPLACE FUNCTION research_keep_review() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Reviewed document copies are immutable';
END;
$$ LANGUAGE plpgsql;
'''),
    ]
