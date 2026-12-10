from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [migrations.CreateModel(name='AuthBucket', fields=[('key', models.CharField(max_length=64, primary_key=True, serialize=False)), ('window', models.BigIntegerField(db_index=True)), ('attempts', models.PositiveIntegerField(default=0))])]
