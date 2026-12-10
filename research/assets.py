"""Closed asset references, private URLs and safe bounded upload validation."""
from pathlib import PurePosixPath
from uuid import UUID
from django.core.exceptions import ValidationError
from django.urls import reverse
from .validators import validate_document, safe_original_name

MAX_ATTACHMENTS = 20
MAX_STORED_ATTACHMENTS = 100
IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp'}


def clean_attachment_ids(value, work):
    from .assets_models import WorkAttachment
    if value is None:
        value = []
    if not isinstance(value, list) or len(value) > MAX_ATTACHMENTS:
        raise ValidationError(f'Допускается до {MAX_ATTACHMENTS} дополнительных материалов.')
    identities = []
    try:
        for item in value:
            if not isinstance(item, (str, UUID)):
                raise ValueError
            identity = str(UUID(str(item)))
            if identity in identities:
                raise ValueError
            identities.append(identity)
    except (ValueError, TypeError, AttributeError):
        raise ValidationError('Некорректный или повторяющийся дополнительный материал.')
    known = {str(item.pk) for item in WorkAttachment.objects.filter(work=work, pk__in=identities).exclude(file='')}
    if set(identities) != known:
        raise ValidationError('Дополнительный материал не принадлежит этой работе.')
    return identities


def clean_cover(value, work, *, actor=None, source=None):
    if value in (None, ''):
        return None
    from .models import WorkImage
    identity = getattr(value, 'pk', value)
    try:
        image = WorkImage.objects.get(pk=identity, work=work)
    except (WorkImage.DoesNotExist, ValueError, TypeError, OverflowError, ValidationError):
        raise ValidationError('Выберите фотографию этой работы.')
    if actor is not None:
        if actor.role != 'CURATOR' and not covers_enabled(work.division) and getattr(source, 'cover_image_id', None) != image.pk:
            raise ValidationError('Куратор запретил добавление и замену фотографий карточек.')
        if actor.role == 'MODERATOR':
            from .access import can_moderate
            if not can_moderate(actor, work):
                raise ValidationError('Фотография недоступна для проверки.')
            submitted = getattr(source, 'cover_image_id', None) == image.pk
            def referenced(node):
                if not isinstance(node, dict):
                    return False
                if node.get('type') == 'image' and str((node.get('attrs') or {}).get('id', '')) == str(image.pk):
                    return True
                return any(referenced(child) for child in node.get('content', []) if isinstance(child, dict))
            submitted = submitted or referenced(getattr(source, 'body', {}) or {})
            if image.uploaded_by_id != actor.pk and not submitted:
                raise ValidationError('Модератор может выбрать свою фотографию или изображение отправленной версии.')
        elif actor.role != 'CURATOR' and (actor.role != 'STUDENT' or work.owner_id != actor.pk):
            raise ValidationError('Фотография недоступна для редактирования.')
    return image


def validate_asset_metadata(metadata, work):
    metadata.attachments = clean_attachment_ids(getattr(metadata, 'attachments', []), work)
    metadata.cover_image = clean_cover(getattr(metadata, 'cover_image_id', None), work)
    return metadata


def normalize_asset_refs(data, work, *, actor=None, source=None):
    cleaned = dict(data)
    if 'attachments' in cleaned:
        cleaned['attachments'] = clean_attachment_ids(cleaned['attachments'], work)
    if 'cover_image' in cleaned:
        cleaned['cover_image'] = clean_cover(cleaned['cover_image'], work, actor=actor, source=source)
    return cleaned


def save_assets(actor, work, draft, data):
    """Apply already-uploaded references inside the caller's locked transaction."""
    for name, value in normalize_asset_refs({key:data[key] for key in ('attachments','cover_image') if key in data}, work, actor=actor, source=draft).items():
        setattr(draft, name, value)
    return validate_asset_metadata(draft, work)


def validate_attachment(upload):
    if PurePosixPath(safe_original_name(upload.name)).suffix.casefold() in IMAGE_SUFFIXES:
        from .image_uploads import clean_image
        result = clean_image(upload)
        return result['content'], {'original_name':result['original_name'][:180], 'mime_type':result['mime_type']}
    return upload, validate_document(upload)


def covers_enabled(division=None):
    from archive.models import ArchiveSettings
    return ArchiveSettings.objects.filter(pk=1, allow_card_images=True).exists() and (division is None or division.allow_card_images)


def cover_url(work, metadata, user=None, preview=False):
    identity = getattr(metadata, 'cover_image_id', None)
    if not identity:
        return ''
    from .access import private_works
    private = bool(user and getattr(user, 'is_authenticated', False) and private_works(user).filter(pk=work.pk).exists())
    if not covers_enabled(work.division) and not (preview and private):
        return ''
    return reverse('research:cover_image', args=[work.pk, identity])


def asset_context(work, metadata, user=None, editing=False):
    from .assets_models import WorkAttachment
    if not work or not getattr(work, 'pk', None):
        return {'assets': [], 'cover_url':'', 'assets_work':work, 'assets_editing':editing, 'assets_allowed':covers_enabled(work.division if work else None)}
    ids = getattr(metadata, 'attachments', []) or []
    rows = {str(item.pk): item for item in WorkAttachment.objects.filter(work=work, pk__in=ids)}
    assets = []
    for identity in ids:
        item = rows.get(str(identity))
        if item:
            assets.append({'id':str(item.pk), 'name':item.original_name, 'size':item.size,
                           'mime_type':item.mime_type,
                           'url':reverse('research:attachment_download', args=[work.pk,item.pk]),
                           'comment_field':'attachment:'+str(item.pk)})
    return {'assets':assets, 'cover_url':cover_url(work,metadata,user,preview=editing), 'assets_work':work,
            'assets_editing':editing, 'assets_allowed':covers_enabled(work.division if work else None)}


def validate_publication_cover(metadata, work):
    from django.conf import settings
    if not getattr(settings, 'REQUIRE_CARD_IMAGE', True) or not covers_enabled(work.division):
        return
    image = getattr(metadata, 'cover_image', None)
    if not image:
        raise ValidationError('Добавьте фотографию карточки 1200 × 675 пикселей в разделе «Дополнительные материалы» перед отправкой работы.')
    if (image.width, image.height) != (1200, 675):
        raise ValidationError('Замените фотографию карточки: требуется размер 1200 × 675 пикселей. Обрежьте или измените размер файла перед загрузкой.')
