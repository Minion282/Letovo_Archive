"""Private immutable uploads referenced by draft/version UUID lists."""
import uuid
from pathlib import PurePosixPath
from django.core.exceptions import ValidationError
from django.db import models


def attachment_path(instance, filename):
    return f'attachments/{instance.work_id}/{uuid.uuid4().hex}{PurePosixPath(filename).suffix.lower()}'


class WorkAttachment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    work = models.ForeignKey('research.Work', on_delete=models.PROTECT, related_name='supplemental_files')
    file = models.FileField(upload_to=attachment_path, max_length=255)
    original_name = models.CharField(max_length=180)
    mime_type = models.CharField(max_length=100)
    size = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError('Загруженный материал неизменяем. Добавьте новый файл.')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Файлы прежних версий сохраняются в истории.')
