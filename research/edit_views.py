"""Research editing and dependent classification fields."""
from django.conf import settings
from uuid import UUID, uuid4
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from accounts.scope import get_active_division, accessible_divisions
from django.views.decorators.http import require_http_methods, require_safe, require_POST

from archive.models import ArchiveSettings, Section, Topic
from .access import private_works, can_edit, can_moderate
from .forms import DraftForm
from .models import WorkDraft
from .document import document_widget_context
from .services import save_draft


def require_editor(request):
    if not ArchiveSettings.objects.filter(pk=1).exists():
        raise Http404
    if request.user.role not in ('STUDENT', 'CURATOR'):
        raise PermissionDenied


def form_error(form, exc):
    if isinstance(exc, ValidationError):
        for error in exc.messages:
            form.add_error(None, error)
    else:
        form.add_error(None, 'Не удалось сохранить файл. Повторите попытку или обратитесь к оператору архива.')


def refresh_initial(request, initial, division):
    """Preserve entered metadata without validating or storing an uploaded file."""
    values = dict(initial)
    for name in DraftForm.base_fields:
        if name != 'main_file' and name in request.POST:
            values[name] = request.POST.get(name)
    for name in ('use_account_name', 'public_author_consent'):
        values[name] = name in request.POST and request.POST.get(name) not in ('', 'false', 'False')
    section_id = request.POST.get('section')
    topic_id = request.POST.get('topic')
    try:
        matches = Topic.objects.filter(pk=topic_id, section_id=section_id, is_active=True, is_deleted=False, section__is_active=True, section__is_deleted=False, section__division=division).exists()
    except (ValueError, TypeError, OverflowError):
        matches = False
    if not matches:
        values['topic'] = ''
    return values


def editor(request, work=None):
    require_editor(request)
    division = work.division if work else get_active_division(request)
    if division is None:
        return redirect('accounts:choose_division')
    if not (work and request.user.role == 'CURATOR') and not accessible_divisions(request.user).filter(pk=division.pk).exists():
        raise Http404
    draft = WorkDraft.objects.filter(work=work).first() if work else None
    if work and draft is None and request.user.role=='CURATOR':
        from .services import METADATA_FIELDS
        draft=WorkDraft(work=work)
        if work.current_version_id:
            for name in METADATA_FIELDS:setattr(draft,name,getattr(work.current_version,name))
    initial = {'expected_revision': work.draft_revision if work else 0, 'public_author_consent': bool(draft and draft.public_author)}
    refreshing = request.method == 'POST' and request.POST.get('intent') == 'refresh_topics'
    if refreshing:
        form = DraftForm(instance=draft, initial=refresh_initial(request, initial, division), user=request.user, division=division)
    else:
        form = DraftForm(request.POST if request.method == 'POST' else None, request.FILES if request.method == 'POST' else None, instance=draft, initial=initial, user=request.user, division=division)
    if request.method == 'POST' and not refreshing and form.is_valid():
        try:
            data = dict(form.cleaned_data, division=division)
            saved = save_draft(request.user, work.pk if work else None, data, form.cleaned_data['expected_revision'], commit_curator=True)
        except (ValidationError, OSError) as exc:
            form_error(form, exc)
        else:
            messages.success(request, 'Изменения черновика сохранены.' if work else 'Черновик сохранён. Проверьте данные и подтвердите отправку отдельным действием.')
            return redirect('research:edit' if request.POST.get('intent') == 'create_document' else 'research:detail', pk=saved.pk)
    context = {
        'form': form, 'work': work, 'draft': draft,
        'account_name': form.account_name,
        'topics_refreshed': refreshing,
        'refresh_upload_lost': refreshing and bool(request.FILES.get('main_file')),
        'upload_limit_mib': settings.MAX_UPLOAD_BYTES // (1024 * 1024),
        'division':division,
        'topics_url':reverse('research:topics') + (f'?work={work.pk}' if work else ''),
        'document_prepare_url':reverse('research:prepare_document'),
        'document_prepare_token':str(uuid4()) if work is None else '',
        'document_division_id':division.pk,
        'document_work_id':str(work.pk) if work else '',
        'document_autosave_url':reverse('research:autosave', args=[work.pk]) if work else '',
    }
    context['is_material']=(form['kind'].value()=='MATERIAL')
    from .review_fields import comment_rows
    context['metadata_comment_rows']=comment_rows(getattr(draft,'metadata_comments',[]) if draft else [],draft)
    from .assets import asset_context
    context.update(asset_context(work,draft,request.user,editing=True))
    from .assets import covers_enabled
    context['assets_allowed']=covers_enabled(division)
    context.update(document_widget_context(form, work, mode='edit'))
    context['material_document_comments'] = [note for note in context['document_initial']['comments'] if not note['resolved']]
    return render(request, 'research/edit.html', context)


@login_required
@require_http_methods(['GET', 'POST'])
def new(request):
    return editor(request)


@login_required
@require_http_methods(['GET', 'POST'])
def edit(request, pk):
    if not ArchiveSettings.objects.filter(pk=1).exists():
        raise Http404
    work = get_object_or_404(private_works(request.user), pk=pk)
    if not can_edit(request.user, work):
        raise Http404
    return editor(request, work)


@login_required
@require_safe
def topics(request):
    if request.user.role=='MODERATOR':
        if not request.GET.get('work'):raise PermissionDenied
    else:require_editor(request)
    division = get_active_division(request)
    if request.GET.get('work'):
        try:
            work_pk = UUID(request.GET['work'])
        except (ValueError, TypeError, AttributeError):
            raise Http404
        work = get_object_or_404(private_works(request.user), pk=work_pk)
        if not can_edit(request.user, work) and not (can_moderate(request.user,work) and work.status=='PENDING_REVIEW'):
            raise Http404
        division = work.division
    try:
        section_id = int(request.GET.get('section', ''))
    except (ValueError, TypeError, OverflowError):
        section_id = None
    sections = Section.objects.filter(pk=section_id, is_deleted=False, division=division)
    if request.user.role == 'STUDENT':
        sections = sections.filter(is_active=True)
    section = sections.first() if section_id and 0 < section_id <= 9223372036854775807 else None
    items = list(Topic.objects.filter(section=section, is_active=True, is_deleted=False).values('id', 'name')) if section and getattr(division,'uses_topics',True) else []
    response = JsonResponse({'section': section.pk if section else None, 'topics': items})
    response['Cache-Control'] = 'private, no-store, max-age=0'
    return response


def json_response(data, status=200):
    response = JsonResponse(data, status=status)
    response['Cache-Control'] = 'private, no-store, max-age=0'
    return response


def json_editor_access(request):
    if not request.user.is_authenticated or not request.user.is_active or request.user.role not in ('STUDENT','CURATOR'):
        return json_response({'error':'Войдите в активную учётную запись автора, чтобы сохранять документ.'}, status=403)
    if not ArchiveSettings.objects.filter(pk=1).exists():
        raise Http404
    return None


@require_POST
def prepare_document(request):
    denied = json_editor_access(request)
    if denied is not None:
        return denied
    try:
        token = UUID(request.POST.get('token',''))
    except (ValueError, TypeError, AttributeError):
        return json_response({'error':'Не удалось определить новый документ. Обновите страницу.'}, status=400)
    raw_division = request.POST.get('division')
    try:
        division = int(raw_division) if raw_division else get_active_division(request)
    except (ValueError, TypeError, OverflowError):
        return json_response({'error':'Выберите доступный раздел архива.'}, status=400)
    if division is None:
        return json_response({'error':'Выберите раздел архива перед созданием работы.'}, status=400)
    from .services import prepare_document as prepare_service
    try:
        work, created = prepare_service(request.user, token, division)
    except ValidationError as exc:
        return json_response({'error':' '.join(exc.messages)}, status=409 if getattr(exc, 'code', None) == 'stale_revision' else 400)
    except PermissionDenied:
        return json_response({'error':'Учётная запись больше не может создавать документы.'}, status=403)
    return json_response({'work_id':str(work.pk), 'edit_url':reverse('research:edit',args=[work.pk]), 'upload_url':reverse('research:upload_image',args=[work.pk]), 'autosave_url':reverse('research:autosave',args=[work.pk]), 'revision':work.draft_revision, 'created':created}, status=201 if created else 200)


@require_POST
def autosave(request, pk):
    denied = json_editor_access(request)
    if denied is not None:
        return denied
    work = get_object_or_404(private_works(request.user), pk=pk)
    if not can_edit(request.user, work):
        if work.owner_id == request.user.pk:
            return json_response({'error':'Работа уже отправлена или больше недоступна для редактирования. Обновите страницу.', 'revision':work.draft_revision}, status=409)
        raise Http404
    draft = get_object_or_404(WorkDraft,work=work)
    # Browser-selected attachments are deliberately excluded from background saves.
    form = DraftForm(request.POST, instance=draft, user=request.user, division=work.division)
    if not form.is_valid():
        errors = {field:[str(message) for message in messages] for field,messages in form.errors.items()}
        return json_response({'error':'Не удалось сохранить текст и сведения. Проверьте поля формы.', 'errors':errors}, status=400)
    try:
        saved = save_draft(request.user, pk, dict(form.cleaned_data, division=work.division), form.cleaned_data['expected_revision'])
    except ValidationError as exc:
        code = getattr(exc, 'code', None)
        stale = code == 'stale_revision' or any(getattr(error, 'code', None) == 'stale_revision' for error in getattr(exc, 'error_list', []))
        work.refresh_from_db()
        return json_response({'error':' '.join(exc.messages), 'revision':work.draft_revision}, status=409 if stale else 400)
    except PermissionDenied:
        return json_response({'error':'Учётная запись больше не может сохранять документы.'}, status=403)
    except Http404:
        return json_response({'error':'Состояние работы или доступ к ней изменились во время сохранения. Обновите страницу.'}, status=409)
    return json_response({'work_id':str(saved.pk), 'revision':saved.draft_revision, 'saved':'text_and_metadata', 'message':'Текст и сведения сохранены. Приложение сохраняется отдельным действием.'})
