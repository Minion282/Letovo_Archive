from getpass import getpass
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from accounts.models import User
from archive.models import Bootstrap


class Command(BaseCommand):
    help = 'Безопасно восстановить пароль исходного куратора без создания учётных записей.'

    def handle(self, *args, **options):
        with transaction.atomic():
            bootstrap = Bootstrap.objects.select_for_update().filter(pk=1).first()
            if not bootstrap or not bootstrap.closed_at or not bootstrap.curator_id:
                raise CommandError('Исходный куратор не подтверждён. Восстановите корректную резервную копию БД; команда не создаёт пользователя.')
            curator = User.objects.select_for_update().filter(pk=bootstrap.curator_id, role=User.Role.CURATOR, is_active=True).first()
            if not curator or User.objects.filter(role=User.Role.CURATOR).count() != 1:
                raise CommandError('Состояние куратора противоречиво. Восстановите исходную учётную запись из корректной резервной копии.')
            try:
                password = getpass('Новый пароль: ')
                confirmation = getpass('Повторите пароль: ')
            except (EOFError, KeyboardInterrupt):
                raise CommandError('Восстановление отменено; пароль не изменён.')
            if password != confirmation:
                raise CommandError('Пароли не совпадают; пароль не изменён.')
            try:
                validate_password(password, curator)
            except ValidationError as error:
                raise CommandError(' '.join(error.messages))
            curator.set_password(password)
            curator.save(update_fields=['password'])
        self.stdout.write(self.style.SUCCESS('Пароль исходного куратора обновлён. ID, роль и закрытие регистрации сохранены.'))
