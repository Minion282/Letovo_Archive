import uuid
from pathlib import Path
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.core.exceptions import ValidationError
from django.utils import timezone
from archive.models import default_division_id


def private_file_path(instance, filename):
    return f'documents/{uuid.uuid4().hex}{Path(filename).suffix.lower()}'


class Work(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'DRAFT', 'Черновик'
        PENDING_REVIEW = 'PENDING_REVIEW', 'Ожидает проверки'
        AWAITING_TOPIC = 'AWAITING_TOPIC', 'Одобрено · ожидает тему'
        CHANGES_REQUESTED = 'CHANGES_REQUESTED', 'На доработке'
        REJECTED = 'REJECTED', 'Отклонено'
        PUBLISHED = 'PUBLISHED', 'Опубликовано'
        WITHDRAWN = 'WITHDRAWN', 'Снято с публикации'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='works')
    division = models.ForeignKey('archive.Division', on_delete=models.PROTECT, related_name='works', default=default_division_id)
    legacy_file_only = models.BooleanField(default=False, editable=False)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.DRAFT, db_index=True)
    current_version = models.ForeignKey('WorkVersion', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    published_version = models.ForeignKey('WorkVersion', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)
    draft_revision = models.PositiveIntegerField(default=0)
    is_current_for_student = models.BooleanField('Текущая работа ученика', default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', 'id']
        indexes = [models.Index(fields=['owner', 'status']), models.Index(fields=['status', '-published_at'])]
        constraints = [
            models.CheckConstraint(
                condition=~Q(status='PUBLISHED') | (Q(published_version__isnull=False) & Q(published_at__isnull=False)),
                name='published_requires_snapshot',
            ),
            models.UniqueConstraint(
                fields=['owner', 'division'], condition=Q(is_current_for_student=True),
                name='unique_student_current_work_per_division',
            ),
        ]

    @property
    def title(self):
        if self.current_version_id:
            return self.current_version.title
        try:
            return self.draft.title or 'Исследование без названия'
        except WorkDraft.DoesNotExist:
            return 'Исследование без названия'

    def __str__(self):
        return self.title


class DeletedWorkIdentity(models.Model):
    """Prevent a delayed prepare request from recreating a permanently deleted UUID."""
    id = models.UUIDField(primary_key=True, editable=False)
    deleted_at = models.DateTimeField(auto_now_add=True)


class Metadata(models.Model):
    class Kind(models.TextChoices):
        RESEARCH = 'RESEARCH', 'Исследование'
        MATERIAL = 'MATERIAL', 'Материал'
        PROJECT = 'PROJECT', 'Исследование'

    title = models.CharField('Название', max_length=255, blank=True)
    body = models.JSONField('Текст работы', default=dict, blank=True)
    attachments = models.JSONField('Дополнительные материалы', default=list, blank=True)
    cover_image = models.ForeignKey('WorkImage', null=True, blank=True, on_delete=models.PROTECT, related_name='+', verbose_name='Фотография карточки')
    research_year = models.PositiveSmallIntegerField('Год работы', null=True, blank=True)
    abstract = models.TextField('Аннотация', max_length=10000, blank=True)
    keywords = models.CharField('Ключевые слова', max_length=1000, blank=True)
    kind = models.CharField('Тип работы', max_length=12, choices=Kind.choices, default=Kind.RESEARCH)
    section = models.ForeignKey('archive.Section', on_delete=models.PROTECT, null=True, blank=True)
    topic = models.ForeignKey('archive.Topic', on_delete=models.PROTECT, null=True, blank=True)
    public_author = models.CharField('Публичное имя автора', max_length=200, blank=True)
    main_file = models.FileField('Файл исследования', upload_to=private_file_path, max_length=255, blank=True)
    original_name = models.CharField(max_length=255, blank=True)
    mime_type = models.CharField(max_length=100, blank=True)

    class Meta:
        abstract = True

    @property
    def keyword_list(self):
        return [word.strip() for word in self.keywords.split(',') if word.strip()]

    def clean(self):
        super().clean()
        if self.research_year is not None and not 1900 <= self.research_year <= timezone.localdate().year:
            raise ValidationError({'research_year': 'Укажите год работы от 1900 до текущего года.'})
        if self.topic_id and self.section_id != self.topic.section_id:
            raise ValidationError({'topic': 'Тема должна принадлежать выбранной категории.'})


class WorkDraft(Metadata):
    annotations = models.JSONField('Замечания к тексту', default=list, blank=True)
    metadata_comments = models.JSONField('Замечания к полям и материалам', default=list, blank=True)
    work = models.OneToOneField(Work, on_delete=models.CASCADE, related_name='draft')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(research_year__isnull=True) | Q(research_year__gte=1900, research_year__lte=9999), name='draft_research_year_range')]


class WorkVersion(Metadata):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    work = models.ForeignKey(Work, on_delete=models.PROTECT, related_name='versions')
    number = models.PositiveIntegerField()
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['number']
        constraints = [models.UniqueConstraint(fields=['work', 'number'], name='unique_work_version_number'), models.CheckConstraint(condition=Q(number__gte=1), name='positive_version_number'), models.CheckConstraint(condition=Q(research_year__isnull=True) | Q(research_year__gte=1900, research_year__lte=9999), name='version_research_year_range')]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError('Отправленная версия неизменяема.')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Отправленные версии сохраняются в истории.')


class ModerationDecision(models.Model):
    class Action(models.TextChoices):
        APPROVED = 'APPROVED', 'Одобрено и опубликовано'
        APPROVED_PENDING_TOPIC = 'APPROVED_PENDING_TOPIC', 'Одобрено · ожидает тему'
        CHANGES_REQUESTED = 'CHANGES_REQUESTED', 'Возвращено на доработку'
        REJECTED = 'REJECTED', 'Отклонено'

    annotated_body = models.JSONField('Проверенная копия с замечаниями', default=dict, blank=True)
    annotations = models.JSONField('Замечания к выделениям', default=list, blank=True)
    metadata_comments = models.JSONField('Замечания к полям и материалам', default=list, blank=True)
    version = models.OneToOneField(WorkVersion, on_delete=models.PROTECT, related_name='decision')
    moderator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=24, choices=Action.choices)
    comment = models.TextField(max_length=5000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(action__in=('APPROVED', 'APPROVED_PENDING_TOPIC')) | ~Q(comment=''),
                name='decision_reason_required',
            ),
        ]


class WorkEvent(models.Model):
    work = models.ForeignKey(Work, on_delete=models.PROTECT, related_name='events')
    version = models.ForeignKey(WorkVersion, on_delete=models.PROTECT, related_name='events')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=24)
    comment = models.TextField(max_length=5000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']
        constraints = [models.UniqueConstraint(fields=['version'], condition=Q(action='SUBMISSION_RECALLED'), name='one_recall_per_version')]

    @property
    def action_label(self):
        return {'SUBMITTED':'Отправлено на проверку', 'METADATA_EDITED':'Модератор уточнил данные работы', 'CURATOR_EDITED':'Куратор сохранил новую редакцию', 'SUBMISSION_RECALLED':'Отозвано автором в черновик', 'MODERATOR_RESET_DRAFT':'Возвращено в черновик при сбросе назначений', 'APPROVED':'Одобрено и опубликовано', 'APPROVED_PENDING_TOPIC':'Одобрено в ожидании темы', 'PUBLISHED_AFTER_TOPIC':'Опубликовано после назначения темы', 'CHANGES_REQUESTED':'Возвращено на доработку', 'REJECTED':'Отклонено', 'DIRECT_PUBLISHED':'Прямая публикация куратора', 'WITHDRAWN':'Снято с публикации', 'WITHDRAWAL_DENIED':'Запрос на снятие отклонён', 'RESTORED':'Публикация восстановлена', 'REVIEW_RESTORED':'Восстановлена копия текста с замечаниями'}.get(self.action, self.action)


class WithdrawalRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Ожидает решения'
        APPROVED = 'APPROVED', 'Одобрен'
        DENIED = 'DENIED', 'Отклонён'

    work = models.ForeignKey(Work, on_delete=models.CASCADE, related_name='withdrawal_requests')
    reason = models.TextField(max_length=5000, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']
        constraints = [models.UniqueConstraint(fields=['work'], condition=Q(status='PENDING'), name='one_pending_withdrawal_per_work')]


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifications')
    work = models.ForeignKey(Work, on_delete=models.PROTECT)
    event = models.OneToOneField(WorkEvent, on_delete=models.PROTECT)
    message = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [models.Index(fields=['user', 'read_at'])]


class WorkImage(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='work_images', editable=False)
    work = models.ForeignKey(Work, on_delete=models.PROTECT, related_name='inline_images')
    image = models.FileField(upload_to='inline_images/%Y/%m/', max_length=255)
    original_name = models.CharField(max_length=180)
    mime_type = models.CharField(max_length=30)
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']


from .assets_models import WorkAttachment
from .likes_models import WorkLike
