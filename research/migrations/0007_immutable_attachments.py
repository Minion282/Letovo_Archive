from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('research', '0006_assets_and_review_fields')]
    operations = [migrations.RunSQL(
        'CREATE TRIGGER research_attachment_immutable BEFORE UPDATE OR DELETE ON research_workattachment FOR EACH ROW EXECUTE FUNCTION research_keep_version();',
        'DROP TRIGGER IF EXISTS research_attachment_immutable ON research_workattachment;',
    )]
