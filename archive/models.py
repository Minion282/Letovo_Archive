import unicodedata
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import models, transaction
from django.db.models import Q
from .image_validation import validate_logo, logo_upload_path


class Bootstrap(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    closed_at = models.DateTimeField(null=True, blank=True, editable=False)
    curator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='bootstrap_registration', editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name='bootstrap_singleton'),
            models.CheckConstraint(condition=(Q(closed_at__isnull=True, curator__isnull=True) | Q(closed_at__isnull=False, curator__isnull=False)), name='bootstrap_closure_consistent'),
        ]


class ArchiveSettings(models.Model):
    THEMES = [('forest', 'Лесной'), ('blue', 'Синий'), ('burgundy', 'Бордовый'), ('letovo', 'Летово')]
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    name = models.CharField('Название архива', max_length=180)
    description = models.TextField('Описание', max_length=15000)
    organization = models.CharField('Образовательная организация', max_length=180, blank=True)
    logo = models.ImageField('Логотип организации', upload_to=logo_upload_path, validators=[validate_logo], blank=True, max_length=255)
    about = models.TextField('Об архиве', max_length=15000, blank=True)
    theme = models.CharField('Цветовая тема', max_length=20, choices=THEMES, default='forest')
    registration_code_hash = models.CharField(max_length=256, editable=False)
    encrypted_registration_code = models.TextField(blank=True, default='', editable=False)
    allow_card_images = models.BooleanField('Показывать фотографии в карточках работ', default=True)
    registration_open = models.BooleanField('Разрешить регистрацию учеников и модераторов', default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(id=1), name='archive_settings_singleton')]

    def set_registration_code(self, value):
        from .codes import encrypt_code
        self.registration_code_hash = make_password(value)
        self.encrypted_registration_code = encrypt_code(value)

    def get_registration_code(self):
        from .codes import decrypt_code
        value = decrypt_code(self.encrypted_registration_code)
        return value if value and self.check_registration_code(value) else None

    def check_registration_code(self, value):
        valid = bool(self.registration_code_hash) and check_password(value, self.registration_code_hash)
        if valid and not self.encrypted_registration_code:
            from .codes import remember_valid_code
            remember_valid_code(self, value)
        return valid

    def remember_registration_code(self, value):
        if not self.check_registration_code(value):
            return False
        from .codes import remember_valid_code
        remember_valid_code(self, value)
        return True


def normalize_name(value):
    return unicodedata.normalize('NFKC', ' '.join(value.strip().split())).casefold()


def default_division_id():
    return Division.objects.filter(is_deleted=False).order_by('order', 'pk').values_list('pk', flat=True).first()


class Division(models.Model):
    name = models.CharField('Название раздела архива', max_length=120)
    description = models.TextField('Описание раздела архива', max_length=3000)
    normalized_name = models.CharField(max_length=160, editable=False)
    order = models.PositiveIntegerField('Позиция', default=None, editable=False)
    is_active = models.BooleanField('Доступно для новых работ', default=True)
    is_deleted = models.BooleanField(default=False, editable=False)
    registration_code_hash = models.CharField(max_length=256, editable=False, blank=True)
    allow_card_images = models.BooleanField('Разрешить фотографии карточек (обязательны при публикации)', default=True)
    registration_open = models.BooleanField('Разрешить регистрацию в разделе архива', default=True)
    uses_topics = models.BooleanField('Использовать темы внутри категорий', default=True)
    encrypted_registration_code = models.TextField(blank=True, default='', editable=False)

    class Meta:
        ordering = ['order', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['order'], name='unique_division_position', deferrable=models.Deferrable.DEFERRED),
            models.CheckConstraint(condition=Q(order__gte=1), name='division_positive_position'),
            models.CheckConstraint(condition=Q(description__regex=r'\S'), name='division_description_required'),
            models.UniqueConstraint(fields=['normalized_name'], condition=Q(is_deleted=False), name='unique_active_division_name'),
        ]

    def set_registration_code(self, value):
        from .codes import encrypt_code
        self.registration_code_hash = make_password(value)
        self.encrypted_registration_code = encrypt_code(value)

    def get_registration_code(self):
        from .codes import decrypt_code
        value = decrypt_code(self.encrypted_registration_code)
        return value if value and self.check_registration_code(value) else None

    def check_registration_code(self, value):
        valid = bool(self.registration_code_hash) and check_password(value, self.registration_code_hash)
        if valid and not self.encrypted_registration_code:
            from .codes import remember_valid_code
            remember_valid_code(self, value)
        return valid

    def remember_registration_code(self, value):
        if not self.check_registration_code(value):
            return False
        from .codes import remember_valid_code
        remember_valid_code(self, value)
        return True

    def save(self, *args, **kwargs):
        self.name = ' '.join(self.name.strip().split())
        self.normalized_name = normalize_name(self.name)
        if self._state.adding:
            with transaction.atomic():
                Bootstrap.objects.select_for_update().get(pk=1)
                divisions = list(type(self).objects.select_for_update().order_by('order', 'pk'))
                self.order = max((item.order for item in divisions), default=0) + 1
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Section(models.Model):
    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name='categories', default=default_division_id, verbose_name='Раздел архива')
    name = models.CharField('Название категории', max_length=120)
    description = models.TextField('Описание категории', max_length=2000)
    normalized_name = models.CharField(max_length=160, editable=False)
    order = models.PositiveIntegerField('Позиция', default=None, editable=False)
    is_active = models.BooleanField('Доступна для новых работ', default=True)
    is_hidden = models.BooleanField('Скрыть от посетителей', default=False)
    is_deleted = models.BooleanField(default=False, editable=False)

    class Meta:
        ordering = ['order', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['division', 'order'], name='unique_section_position', deferrable=models.Deferrable.DEFERRED),
            models.CheckConstraint(condition=Q(order__gte=1), name='section_positive_position'),
            models.CheckConstraint(condition=Q(description__regex=r'\S'), name='category_description_required'),
            models.UniqueConstraint(fields=['division', 'normalized_name'], condition=Q(is_deleted=False), name='unique_category_in_division'),
        ]

    def save(self, *args, **kwargs):
        self.name = ' '.join(self.name.strip().split())
        self.normalized_name = normalize_name(self.name)
        if self._state.adding:
            from .ordering import lock_taxonomy, sequential_positions
            with transaction.atomic():
                sections = [section for section in lock_taxonomy() if section.division_id == self.division_id]
                sequential_positions(sections)
                self.order = len(sections) + 1
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Topic(models.Model):
    section = models.ForeignKey(Section, on_delete=models.PROTECT, related_name='topics', verbose_name='Категория')
    name = models.CharField('Название темы', max_length=120)
    description = models.TextField('Описание темы', max_length=2000, default='')
    normalized_name = models.CharField(max_length=160, editable=False)
    order = models.PositiveIntegerField('Позиция', default=None, editable=False)
    is_active = models.BooleanField('Доступна для новых работ', default=True)
    is_deleted = models.BooleanField(default=False, editable=False)

    class Meta:
        ordering = ['order', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['section', 'normalized_name'], condition=Q(is_deleted=False), name='unique_topic_in_section'),
            models.UniqueConstraint(fields=['section', 'order'], name='unique_topic_position', deferrable=models.Deferrable.DEFERRED),
            models.CheckConstraint(condition=Q(order__gte=1), name='topic_positive_position'),
            models.CheckConstraint(condition=Q(description__regex=r'\S'), name='topic_description_required'),
        ]

    def save(self, *args, **kwargs):
        self.name = ' '.join(self.name.strip().split())
        self.normalized_name = normalize_name(self.name)
        if self._state.adding:
            from .ordering import lock_taxonomy, lock_topics, sequential_positions
            with transaction.atomic():
                lock_taxonomy()
                topics = lock_topics(self.section_id)
                sequential_positions(topics)
                self.order = len(topics) + 1
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.section.name} / {self.name}'
