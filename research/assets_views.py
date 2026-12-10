"""Work-scoped supplementary downloads and explicitly published card photos."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe
from archive.models import ArchiveSettings
from .access import can_edit, can_moderate, private_works
from .assets import MAX_STORED_ATTACHMENTS, covers_enabled, validate_attachment
from .assets_forms import AttachmentUploadForm, CoverUploadForm
from .assets_models import WorkAttachment
from .image_uploads import clean_image
from .models import Work, WorkImage

SESSION_COVERS = 'research_uploaded_cover_ids'


def configured():
    if not ArchiveSettings.objects.filter(pk=1).exists():
        raise Http404


def response_json(data, status=200):
    response = JsonResponse(data, status=status)
    response['Cache-Control'] = 'private, no-store, max-age=0'
    return response


def may_upload_cover(actor, work):
    return can_edit(actor, work) or (can_moderate(actor, work) and work.status == Work.Status.PENDING_REVIEW)


def remember_cover(request, work, image):
    values = request.session.get(SESSION_COVERS, {})
    if not isinstance(values, dict):
        values = {}
    values[str(work.pk)] = [*values.get(str(work.pk), [])[-99:], str(image.pk)]
    # Bound session growth; each request remains authenticated and work-scoped.
    request.session[SESSION_COVERS] = dict(list(values.items())[-20:])


@login_required
@require_POST
def upload_attachment(request, pk):
    configured()
    get_object_or_404(private_works(request.user), pk=pk)
    form = AttachmentUploadForm(request.POST, request.FILES)
    if not form.is_valid():
        return response_json({'error':'Выберите дополнительный материал.'}, 400)
    saved_name, storage = None, None
    try:
        with transaction.atomic():
            from .services import locked_work, current_actor
            work, actor = locked_work(pk), current_actor(request.user)
            if not can_edit(actor, work):
                raise Http404
            if WorkAttachment.objects.filter(work=work).count() >= MAX_STORED_ATTACHMENTS:
                raise ValidationError('Достигнут предел сохранённых материалов этой работы.')
            content, metadata = validate_attachment(form.cleaned_data['file'])
            asset = WorkAttachment(work=work, original_name=metadata['original_name'][:180], mime_type=metadata['mime_type'], size=content.size)
            asset.file.save(content.name, content, save=False)
            saved_name, storage = asset.file.name, asset.file.storage
            asset.full_clean()
            asset.save()
    except (ValidationError, OSError) as exc:
        if saved_name and storage:
            storage.delete(saved_name)
        return response_json({'error':' '.join(exc.messages) if isinstance(exc,ValidationError) else 'Материал не сохранён. Повторите попытку.'},400)
    except Exception:
        if saved_name and storage:
            storage.delete(saved_name)
        raise
    return response_json({'id':str(asset.pk),'name':asset.original_name,'size':asset.size,'mime_type':asset.mime_type,
                          'url':reverse('research:attachment_download',args=[work.pk,asset.pk])},201)


@login_required
@require_POST
def upload_cover(request, pk):
    configured()
    get_object_or_404(private_works(request.user), pk=pk)
    form = CoverUploadForm(request.POST, request.FILES)
    if not form.is_valid():
        return response_json({'error':'Выберите фотографию JPEG, PNG или WEBP.'},400)
    saved_name, storage = None, None
    try:
        with transaction.atomic():
            from .services import locked_work, current_actor
            work, actor = locked_work(pk), current_actor(request.user)
            if not may_upload_cover(actor,work):
                raise Http404
            policy = ArchiveSettings.objects.select_for_update().get(pk=1)
            if not (policy.allow_card_images and work.division.allow_card_images) and actor.role != 'CURATOR':
                return response_json({'error':'Куратор запретил добавление фотографий карточек.'},403)
            if WorkImage.objects.filter(work=work).count() >= 200:
                raise ValidationError('Для работы уже загружено максимальное количество изображений.')
            result = clean_image(form.cleaned_data['image'])
            if (result['width'], result['height']) != (1200, 675):
                raise ValidationError('Фотография карточки должна быть 1200 × 675 пикселей. Обрежьте или измените размер изображения и загрузите его снова.')
            image = WorkImage(work=work, uploaded_by=actor, original_name=result['original_name'][:180], mime_type=result['mime_type'], width=result['width'],height=result['height'])
            image.image.save(result['content'].name,result['content'],save=False)
            saved_name, storage = image.image.name,image.image.storage
            image.full_clean(); image.save()
        remember_cover(request,work,image)
    except (ValidationError,OSError) as exc:
        if saved_name and storage:storage.delete(saved_name)
        return response_json({'error':' '.join(exc.messages) if isinstance(exc,ValidationError) else 'Фотография не сохранена. Повторите попытку.'},400)
    except Exception:
        if saved_name and storage:storage.delete(saved_name)
        raise
    return response_json({'id':str(image.pk),'src':reverse('research:cover_image',args=[work.pk,image.pk])},201)


def published(work):
    from archive.views import public_works
    return bool(work.status==Work.Status.PUBLISHED and work.published_version_id and public_works().filter(pk=work.pk).exists())


def private_asset_access(request, work, identity, *, cover=False):
    if not request.user.is_authenticated or not private_works(request.user).filter(pk=work.pk).exists():
        return False
    if request.user.pk==work.owner_id or request.user.role=='CURATOR':
        return True
    if cover:
        if work.versions.filter(cover_image_id=identity).exists():
            return True
        values=request.session.get(SESSION_COVERS,{})
        own_uploads=values.get(str(work.pk),[]) if isinstance(values,dict) else []
        return bool(work.status==Work.Status.PENDING_REVIEW and str(identity) in own_uploads and can_moderate(request.user,work))
    return any(str(identity) in (refs or []) for refs in work.versions.values_list('attachments',flat=True))


def send_file(field, mime_type, *, attachment=False, name=None):
    try:handle=field.open('rb')
    except (OSError,ValueError):raise Http404('Файл отсутствует.')
    response=FileResponse(handle,content_type=mime_type,as_attachment=attachment,filename=name or '')
    response['X-Content-Type-Options']='nosniff'
    response['Cache-Control']='private, no-store, max-age=0'
    if attachment:response['Content-Security-Policy']="default-src 'none'; sandbox"
    return response


@require_safe
def attachment_download(request, pk, attachment_pk):
    configured()
    asset=get_object_or_404(WorkAttachment.objects.select_related('work__published_version'),pk=attachment_pk,work_id=pk)
    work=asset.work
    public=published(work) and str(asset.pk) in (work.published_version.attachments or [])
    if not public and not private_asset_access(request,work,asset.pk):raise Http404
    return send_file(asset.file,asset.mime_type,attachment=True,name=asset.original_name)


@require_safe
def cover_image(request, pk, image_pk):
    configured()
    image=get_object_or_404(WorkImage.objects.select_related('work__published_version'),pk=image_pk,work_id=pk)
    work=image.work
    public=bool(covers_enabled(work.division) and published(work) and work.published_version.cover_image_id==image.pk)
    if not public and not private_asset_access(request,work,image.pk,cover=True):raise Http404
    return send_file(image.image,image.mime_type)
