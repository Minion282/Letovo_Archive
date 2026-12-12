"""Permanent work deletion, retaining immutable history until its parent is removed."""
import logging

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.http import Http404

from .access import can_delete
from .models import (Work, WorkDraft, WorkVersion, WorkImage, WorkAttachment,
                     WorkLike, WorkEvent, ModerationDecision, Notification, DeletedWorkIdentity,
                     WithdrawalRequest)
from .services import current_actor, locked_work
from .storage_references import referenced_file_fields

logger = logging.getLogger(__name__)


def purge_files(files):
    # Versions of one work can share a file; another retained reference must
    # never lose it. Failed IO remains private and is retryable by orphan cleanup.
    for name, storage in files.items():
        if any(model.objects.filter(**{field: name}).exists() for model, field in referenced_file_fields()):
            continue
        try:
            storage.delete(name)
        except OSError:
            logger.exception('Could not remove an unreferenced file after work deletion')


@transaction.atomic
def delete_work(actor, pk, expected_revision, expected_status, confirm=False):
    work = locked_work(pk)
    actor = current_actor(actor)
    if not can_delete(actor, work):
        raise Http404
    if not confirm:
        raise ValidationError('Подтвердите безвозвратное удаление работы.')
    if work.draft_revision != expected_revision or work.status != expected_status:
        raise ValidationError('Работа изменилась. Откройте страницу удаления заново и проверьте её состояние.')
    files = {}
    for model, field in ((WorkDraft, 'main_file'), (WorkVersion, 'main_file'),
                         (WorkImage, 'image'), (WorkAttachment, 'file')):
        for record in model.objects.filter(work_id=pk):
            value = getattr(record, field)
            if value:
                files[value.name] = value.storage
    title = work.title
    DeletedWorkIdentity.objects.create(id=pk)
    # Deferred foreign keys keep this operation atomic. Removing the parent
    # first is the only circumstance in which the DB permits history deletion.
    with connection.cursor() as cursor:
        cursor.execute('DELETE FROM research_work WHERE id = %s', [str(pk)])
    WithdrawalRequest.objects.filter(work_id=pk).delete()
    Notification.objects.filter(work_id=pk).delete()
    WorkEvent.objects.filter(work_id=pk).delete()
    ModerationDecision.objects.filter(version__work_id=pk).delete()
    WorkDraft.objects.filter(work_id=pk).delete()
    WorkVersion.objects.filter(work_id=pk).delete()
    WorkAttachment.objects.filter(work_id=pk).delete()
    WorkImage.objects.filter(work_id=pk).delete()
    WorkLike.objects.filter(work_id=pk).delete()
    transaction.on_commit(lambda: purge_files(files), robust=True)
    return title
