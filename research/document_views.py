"""Permission-checked inline images and explicit restoration of reviewed copies."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from archive.models import ArchiveSettings
from .access import private_works, can_edit
from .document import document_image_ids
from .image_uploads import clean_image
from .models import Work, WorkDraft, WorkImage, ModerationDecision


def require_configured():
    if not ArchiveSettings.objects.filter(pk=1).exists():
        raise Http404


@login_required
@require_POST
def upload_image(request, pk):
    require_configured()
    get_object_or_404(private_works(request.user), pk=pk)
    upload = request.FILES.get('image')
    if not upload:
        return JsonResponse({'error':'Выберите изображение JPEG, PNG или WEBP.'}, status=400)
    saved_name = None
    storage = None
    try:
        with transaction.atomic():
            from .services import locked_work, current_actor
            work = locked_work(pk)
            actor = current_actor(request.user)
            if not can_edit(actor, work):
                raise Http404
            if WorkImage.objects.filter(work=work).count() >= 200:
                raise ValidationError('Для одной работы допускается до 200 загруженных изображений.')
            result = clean_image(upload)
            image = WorkImage(work=work, uploaded_by=actor, original_name=result['original_name'], mime_type=result['mime_type'], width=result['width'], height=result['height'])
            image.image.save(result['content'].name, result['content'], save=False)
            saved_name, storage = image.image.name, image.image.storage
            image.save()
    except (ValidationError, OSError) as exc:
        if saved_name and storage:
            storage.delete(saved_name)
        errors = exc.messages if isinstance(exc, ValidationError) else ['Не удалось сохранить изображение. Повторите попытку.']
        return JsonResponse({'error':' '.join(errors)}, status=400)
    except Exception:
        if saved_name and storage:
            storage.delete(saved_name)
        raise
    response = JsonResponse({'id':str(image.pk), 'src':reverse('research:document_image', args=[work.pk,image.pk]), 'alt':'', 'title':''}, status=201)
    response['Cache-Control'] = 'private, no-store, max-age=0'
    return response


@require_safe
def document_image(request, pk, image_pk):
    require_configured()
    image = get_object_or_404(WorkImage.objects.select_related('work__published_version'), pk=image_pk, work_id=pk)
    work = image.work
    from archive.views import public_works
    public = work.status == Work.Status.PUBLISHED and work.published_version_id and public_works().filter(pk=work.pk).exists() and str(image.pk) in document_image_ids(work.published_version.body)
    permitted = public
    if not permitted and request.user.is_authenticated:
        permitted_work = private_works(request.user).filter(pk=pk).first()
        if permitted_work:
            if request.user.pk == work.owner_id or request.user.role == 'CURATOR':
                permitted = True
            else:
                permitted = any(str(image.pk) in document_image_ids(body) for body in work.versions.values_list('body', flat=True))
    if not permitted:
        raise Http404
    try:
        handle = image.image.open('rb')
    except (OSError, ValueError):
        raise Http404('Изображение отсутствует.')
    response = FileResponse(handle, content_type=image.mime_type)
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'private, no-store, max-age=0'
    response['Content-Disposition'] = 'inline'
    return response


class RestoreReviewForm(forms.Form):
    expected_revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    confirm = forms.BooleanField(label='Подтверждаю восстановление текста и замечаний из неизменяемой проверенной копии')


@login_required
@require_http_methods(['GET', 'POST'])
def restore_review(request, pk, version_pk):
    require_configured()
    work = get_object_or_404(private_works(request.user), pk=pk)
    if not can_edit(request.user, work):
        raise Http404
    decision = get_object_or_404(ModerationDecision.objects.select_related('version'), version_id=version_pk, version__work=work, action='CHANGES_REQUESTED')
    form = RestoreReviewForm(request.POST or None, initial={'expected_revision':work.draft_revision})
    if request.method == 'POST' and form.is_valid():
        from .services import restore_reviewed_document
        try:
            restore_reviewed_document(request.user, pk, version_pk, form.cleaned_data['expected_revision'], form.cleaned_data['confirm'])
        except ValidationError as exc:
            for error in exc.messages:
                form.add_error(None, error)
        else:
            messages.success(request, 'Проверенная копия текста и замечаний восстановлена. Остальные метаданные и приложение сохранены.')
            return redirect('research:edit', pk=pk)
    return render(request, 'research/restore_review.html', {'work':work, 'review':decision, 'form':form})
