from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError('Укажите электронную почту.')
        user = self.model(email=email.strip().lower(), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, *args, **kwargs):
        raise ValueError('Создание административных учётных записей отключено. Используйте первичную регистрацию куратора через веб-интерфейс.')


class User(AbstractUser):
    class Role(models.TextChoices):
        CURATOR = 'CURATOR', 'Куратор'
        STUDENT = 'STUDENT', 'Ученик'
        MODERATOR = 'MODERATOR', 'Модератор'
        READER = 'READER', 'Читатель'

    class ModeratorStatus(models.TextChoices):
        PENDING = 'PENDING', 'На рассмотрении'
        APPROVED = 'APPROVED', 'Одобрена'
        REJECTED = 'REJECTED', 'Отклонена'

    username = None
    email = models.EmailField('Электронная почта', unique=True)
    full_name = models.CharField('ФИО', max_length=200)
    school_class = models.CharField('Класс или год обучения', max_length=40, blank=True)
    role = models.CharField('Роль', max_length=12, choices=Role.choices, default=Role.STUDENT)
    moderator_status = models.CharField('Статус заявки', max_length=12, choices=ModeratorStatus.choices, default=ModeratorStatus.PENDING)
    assigned_moderator = models.ForeignKey('self', verbose_name='Назначенный модератор', null=True, blank=True, on_delete=models.PROTECT, related_name='assigned_students')
    application_comment = models.TextField('Пояснение к решению', blank=True, max_length=3000)
    application_decided_at = models.DateTimeField(null=True, blank=True)
    application_decided_by = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='reviewed_applications')
    objects = UserManager()
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['full_name']

    class Meta:
        ordering = ['full_name', 'id']
        constraints = [
            models.UniqueConstraint(Lower('email'), name='accounts_email_case_insensitive'),
            models.UniqueConstraint(fields=['role'], condition=models.Q(role='CURATOR'), name='accounts_single_curator'),
            models.CheckConstraint(condition=~models.Q(role='CURATOR') | models.Q(is_active=True), name='accounts_curator_active'),
            models.CheckConstraint(condition=models.Q(role__in=['CURATOR', 'STUDENT', 'MODERATOR', 'READER']), name='accounts_valid_role'),
        ]

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values('role').first()
            if original and original['role'] == self.Role.CURATOR and (self.role != self.Role.CURATOR or not self.is_active):
                raise ValidationError('Роль и активность исходного куратора нельзя изменить.')
            if original and original['role'] != self.Role.CURATOR and self.role == self.Role.CURATOR:
                raise ValidationError('Нельзя назначить роль куратора существующему пользователю.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.role == self.Role.CURATOR:
            raise ValidationError('Исходного куратора нельзя удалить.')
        return super().delete(*args, **kwargs)

    @property
    def is_approved_moderator(self):
        return self.is_active and self.role == self.Role.MODERATOR and self.moderator_status == self.ModeratorStatus.APPROVED

    def get_full_name(self):
        return self.full_name

    def get_short_name(self):
        return self.full_name

    def __str__(self):
        return self.full_name or self.email


class AssignmentEvent(models.Model):
    division = models.ForeignKey('archive.Division', null=True, blank=True, on_delete=models.PROTECT, related_name='assignment_events', verbose_name='Раздел')
    student = models.ForeignKey(User, on_delete=models.PROTECT, related_name='assignment_events')
    previous_moderator = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name='previous_assignments')
    moderator = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name='new_assignments')
    actor = models.ForeignKey(User, on_delete=models.PROTECT, related_name='made_assignments')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']


class Membership(models.Model):
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name='memberships', verbose_name='Пользователь')
    division = models.ForeignKey('archive.Division', on_delete=models.PROTECT, related_name='memberships', verbose_name='Раздел')
    assigned_moderator = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name='division_students', verbose_name='Назначенный модератор')
    moderator_request_title = models.CharField('Название работы в заявке', max_length=255, blank=True)
    moderator_request_abstract = models.TextField('Аннотация работы в заявке', max_length=10000, blank=True)
    planned_section = models.ForeignKey('archive.Section', null=True, blank=True, on_delete=models.PROTECT, related_name='planned_memberships', verbose_name='Планируемая категория')
    planned_topic = models.ForeignKey('archive.Topic', null=True, blank=True, on_delete=models.PROTECT, related_name='planned_memberships', verbose_name='Планируемая тема')
    moderator_status = models.CharField('Статус заявки', max_length=12, choices=User.ModeratorStatus.choices, default=User.ModeratorStatus.PENDING)
    application_comment = models.TextField('Пояснение к решению', blank=True, max_length=3000)
    application_decided_at = models.DateTimeField(null=True, blank=True)
    application_decided_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name='reviewed_memberships')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['division__order', 'division_id', 'user__full_name', 'pk']
        constraints = [models.UniqueConstraint(fields=['user', 'division'], name='unique_user_division_membership')]
        indexes = [models.Index(fields=['division', 'moderator_status']), models.Index(fields=['division', 'assigned_moderator'])]

    def clean(self):
        super().clean()
        if self.planned_section_id and self.planned_section.division_id != self.division_id:
            raise ValidationError({'planned_section': 'Категория должна принадлежать разделу участия.'})
        if self.planned_topic_id and (self.planned_topic.section_id != self.planned_section_id or self.planned_topic.section.division_id != self.division_id):
            raise ValidationError({'planned_topic': 'Тема должна принадлежать выбранной категории этого раздела.'})

    def __str__(self):
        return f'{self.user.full_name} · {self.division.name}'
