from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('accounts', '0004_publication_plan')]

    operations = [
        migrations.RemoveConstraint(model_name='user', name='accounts_valid_role'),
        migrations.AlterField(
            model_name='user', name='role',
            field=models.CharField(choices=[('CURATOR', 'Куратор'), ('STUDENT', 'Ученик'), ('MODERATOR', 'Модератор'), ('READER', 'Читатель')], default='STUDENT', max_length=12, verbose_name='Роль'),
        ),
        migrations.AddConstraint(
            model_name='user',
            constraint=models.CheckConstraint(condition=models.Q(role__in=['CURATOR', 'STUDENT', 'MODERATOR', 'READER']), name='accounts_valid_role'),
        ),
    ]
