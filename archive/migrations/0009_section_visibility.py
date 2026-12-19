from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('archive', '0008_unlimited_divisions'),
    ]

    operations = [
        migrations.AddField(
            model_name='section',
            name='is_hidden',
            field=models.BooleanField(default=False, verbose_name='Скрыть от посетителей'),
        ),
    ]
