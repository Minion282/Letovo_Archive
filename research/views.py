from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST, require_safe
from archive.models import ArchiveSettings
from .access import private_works, can_edit, approved_moderator, can_moderate, can_delete, can_publish_approved, can_request_withdrawal
from .forms import SubmitForm, DecisionForm, ApprovedPublicationForm, VisibilityForm, DeleteWorkForm
from .models import Work, WorkDraft, WorkVersion, Notification, WithdrawalRequest
from .services import submit_work, decide_work, publish_approved_work, change_visibility, recall_submission, select_current_work, unresolved_annotations_count


def require_configured():
    if not ArchiveSettings.objects.filter(pk=1).exists():
        raise Http404


def form_error(form, exc):
    if isinstance(exc, ValidationError):
        for error in exc.messages:
            form.add_error(None, error)
    else:
        form.add_error(None, 'Не удалось сохранить файл. Повторите попытку или обратитесь к оператору архива.')


def show_publication_actions(user, work):
    if can_request_withdrawal(user, work):
        work.withdrawal_pending = work.withdrawal_requests.filter(status=WithdrawalRequest.Status.PENDING).exists()
        return True
    return bool(user.is_authenticated and user.is_active and user.role == 'CURATOR' and work.status == Work.Status.PUBLISHED)


@login_required
@require_safe
def detail(request, pk):
    require_configured()
    from .likes import with_likes
    work = get_object_or_404(with_likes(private_works(request.user), request.user, include_visibility=True).select_related('owner__assigned_moderator'),pk=pk)
    editable = can_edit(request.user,work)
    draft = WorkDraft.objects.filter(work=work).select_related('section','topic').first() if request.user.pk == work.owner_id or request.user.role == 'CURATOR' else None
    snapshot = work.current_version
    show_draft = draft is not None and work.status in (Work.Status.DRAFT, Work.Status.CHANGES_REQUESTED)
    metadata = draft if show_draft else snapshot or draft
    display_title = (metadata.title or 'Исследование без названия') if metadata else work.title
    from accounts.scope import assigned_moderator_for
    remaining = unresolved_annotations_count(draft) if draft else 0
    from .review_fields import comment_rows
    from .assets import asset_context
    extra_context=asset_context(work,metadata,request.user) if metadata else {}
    versions=list(work.versions.select_related('section','topic','decision','decision__moderator'))
    from .review_changes import attach_review_changes
    review_changes = attach_review_changes(versions, list(work.events.filter(action='METADATA_EDITED').select_related('actor')))
    extra_context['latest_review_changes'] = review_changes[-1] if review_changes else None
    extra_context['can_delete_work'] = can_delete(request.user, work)
    extra_context['show_publication_actions'] = show_publication_actions(request.user, work)
    extra_context['can_finish_publication'] = work.status == Work.Status.AWAITING_TOPIC and can_publish_approved(request.user, work)
    for version in versions:
        version.review_comment_rows=comment_rows(version.decision.metadata_comments,version) if hasattr(version,'decision') else []
    extra_context['metadata_comment_rows']=comment_rows(getattr(draft,'metadata_comments',[]) if show_draft and draft else [],draft)
    return render(request,'research/detail.html',dict(extra_context, **{'work':work,'draft':draft,'snapshot':snapshot,'editable':editable,'unresolved_annotations_count':remaining,'can_submit_revisions':editable and remaining == 0 and work.status in ('DRAFT','CHANGES_REQUESTED'),'show_draft':show_draft,'display_title':display_title,'can_recall':request.user.pk == work.owner_id and request.user.role == 'STUDENT' and work.status == Work.Status.PENDING_REVIEW and work.division.is_active and not work.division.is_deleted,'can_decide':can_moderate(request.user, work) and work.status == 'PENDING_REVIEW','versions':versions,'events':work.events.select_related('actor','version'),'metadata':metadata,'assigned_moderator':assigned_moderator_for(work.owner, work.division)}))


@login_required
@require_POST
def mark_current(request, pk):
    require_configured()
    select_current_work(request.user, pk)
    messages.success(request, 'Текущая работа выбрана.')
    return redirect('research:index')


@login_required
@require_http_methods(['GET','POST'])
def submit(request, pk):
    require_configured()
    work = get_object_or_404(private_works(request.user),pk=pk)
    if work.status not in ('DRAFT','CHANGES_REQUESTED') or not can_edit(request.user,work):
        if work.owner_id == request.user.pk and work.status in ('PENDING_REVIEW', 'PUBLISHED'):
            return render(request, 'research/stale_submission.html', {'work': work}, status=409)
        raise Http404
    draft = get_object_or_404(WorkDraft.objects.select_related('section','topic'),work=work)
    remaining = unresolved_annotations_count(draft)
    form = SubmitForm(
        request.POST if request.method == 'POST' else None,
        initial={'expected_revision': work.draft_revision},
        select_current=request.user.role == 'STUDENT',
    )
    if request.method == 'POST' and form.is_valid():
        try:
            submit_work(request.user,pk,form.cleaned_data['expected_revision'],form.cleaned_data['confirm'])
        except ValidationError as exc:
            form_error(form,exc)
        else:
            messages.success(request,'Работа опубликована.' if request.user.role == 'CURATOR' else 'Работа отправлена и ожидает проверки.')
            return redirect('research:detail',pk=pk)
    return render(request,'research/submit.html',{'form':form,'work':work,'metadata':draft,'unresolved_annotations_count':remaining,'can_submit_revisions':remaining == 0})


@login_required
@require_http_methods(['GET','POST'])
def decision(request, pk):
    require_configured()
    work = get_object_or_404(private_works(request.user),pk=pk)
    if not can_moderate(request.user, work):
        raise Http404
    if not work.current_version_id:
        raise Http404
    form = DecisionForm(request.POST or None,initial={'version_pk':work.current_version_id}, work=work, source=work.current_version.body)
    topic_stage = request.POST.get('assign_topic') == '1' and work.division.uses_topics
    if request.method == 'POST' and form.is_valid():
        try:
            decide_work(request.user,pk,form.cleaned_data['version_pk'],form.cleaned_data['action'],form.cleaned_data['comment'],form.cleaned_data['confirm'], annotated_body=form.cleaned_data.get('annotated_body'), annotations=form.cleaned_data.get('annotations'), review_data={name:form.cleaned_data.get('review_'+name) for name in ('title','abstract','kind','research_year','section','topic','keywords','cover_image')}, metadata_comments=form.cleaned_data.get('metadata_comments'), defer_publication=topic_stage and request.POST.get('topic_action') == 'defer')
        except ValidationError as exc:
            if not private_works(request.user).filter(pk=pk).exists():
                raise Http404
            if getattr(exc, 'code', None) == 'publication_topic_required':
                topic_stage = True
            else:
                form_error(form,exc)
        else:
            messages.success(request,'Решение сохранено. Автор получил уведомление.')
            return redirect('research:detail',pk=pk)
    from .document import document_widget_context
    context = {'form':form,'work':work,'metadata':work.current_version,'is_material':work.current_version.kind=='MATERIAL','topics_url':reverse('research:topics')+'?work='+str(work.pk)}
    if topic_stage:
        topic_field = form.fields['review_topic']
        topic_field.queryset = topic_field.queryset.filter(is_active=True, is_deleted=False)
        context.update(topic_stage=True, has_topics=topic_field.queryset.exists())
    from .assets import asset_context
    context.update(asset_context(work,work.current_version,request.user,editing=False))
    context['review_metadata_fields']=[{'field':form['review_'+name],'comment':form[form.comment_field_name(name)] if form.comment_field_name(name) in form.fields else None} for name in ('title','abstract','kind','research_year','section','topic','keywords') if name != 'topic' or not topic_stage]
    context['review_file_comments']=[form[form.comment_field_name(name)] for name in form.comment_targets if name.startswith('attachment:')]
    context.update(document_widget_context(form, work, mode='review'))
    return render(request,'research/decision.html', context)


@login_required
@require_http_methods(['GET', 'POST'])
def finish_publication(request, pk):
    require_configured()
    work = get_object_or_404(private_works(request.user), pk=pk, current_version__isnull=False)
    if not can_publish_approved(request.user, work):
        raise Http404
    if work.status != Work.Status.AWAITING_TOPIC:
        return redirect('research:detail', pk=pk)
    form = ApprovedPublicationForm(
        request.POST if request.method == 'POST' else None, work=work,
        initial={'version_pk': work.current_version_id},
    )
    if request.method == 'POST' and form.is_valid():
        try:
            publish_approved_work(request.user, pk, form.cleaned_data['version_pk'], form.cleaned_data.get('topic'))
        except ValidationError as exc:
            form_error(form, exc)
        else:
            messages.success(request, 'Работа опубликована.')
            return redirect('research:detail', pk=pk)
    topic_field = form.fields.get('topic')
    return render(request, 'research/finish_publication.html', {
        'form': form, 'work': work, 'metadata': work.current_version,
        'no_topics': topic_field is not None and not topic_field.queryset.exists(),
    })


@login_required
@require_http_methods(['GET','POST'])
def delete(request, pk):
    require_configured()
    work = get_object_or_404(private_works(request.user), pk=pk)
    if not can_delete(request.user, work):
        raise Http404
    form = DeleteWorkForm(request.POST if request.method == 'POST' else None,
                          initial={'expected_revision': work.draft_revision, 'expected_status': work.status})
    if request.method == 'POST' and form.is_valid():
        from .deletion import delete_work
        try:
            delete_work(request.user, pk, **form.cleaned_data)
        except ValidationError as error:
            form_error(form, error)
        else:
            messages.success(request, 'Работа и её версии удалены.')
            return redirect('research:index')
    return render(request, 'research/delete.html', {'form': form, 'work': work})


@login_required
@require_http_methods(['GET','POST'])
def visibility(request, pk):
    require_configured()
    if request.user.role != 'CURATOR':
        raise Http404
    work = get_object_or_404(private_works(request.user),pk=pk)
    if work.status not in ('PUBLISHED','WITHDRAWN'):
        raise Http404
    action = 'withdraw' if work.status == 'PUBLISHED' else 'restore'
    form = VisibilityForm(request.POST or None,initial={'expected_status':work.status,'action':action},action=action)
    if request.method == 'POST' and form.is_valid():
        try:
            change_visibility(request.user,pk,**form.cleaned_data)
        except ValidationError as exc:
            form_error(form,exc)
        else:
            messages.success(request,'Публичная видимость работы изменена.')
            return redirect('research:detail',pk=pk)
    return render(request,'research/visibility.html',{'form':form,'work':work,'visibility_action':action})


def document_response(metadata):
    if not metadata.main_file:
        raise Http404('Файл отсутствует.')
    try:
        handle = metadata.main_file.open('rb')
    except (OSError, ValueError):
        raise Http404('Файл отсутствует. Обратитесь к оператору архива.')
    response = FileResponse(handle,as_attachment=True,filename=metadata.original_name,content_type=metadata.mime_type)
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'private, no-store, max-age=0'
    return response


@login_required
@require_safe
def version_download(request, pk, version_pk):
    require_configured()
    work = get_object_or_404(private_works(request.user),pk=pk)
    version = get_object_or_404(WorkVersion,pk=version_pk,work=work)
    return document_response(version)


@login_required
@require_safe
def draft_download(request, pk):
    require_configured()
    work = get_object_or_404(private_works(request.user),pk=pk)
    if request.user.pk != work.owner_id and request.user.role != 'CURATOR':
        raise Http404
    return document_response(get_object_or_404(WorkDraft,work=work))


@require_safe
def public_detail(request, pk):
    require_configured()
    from archive.views import public_works
    work = get_object_or_404(public_works(request.user),pk=pk)
    from .assets import asset_context
    context={'work':work,'metadata':work.published_version,'show_publication_actions':show_publication_actions(request.user, work)}
    context.update(asset_context(work,work.published_version,request.user))
    response = render(request,'research/public_detail.html',context)
    response['Cache-Control'] = 'no-store, max-age=0'
    return response


@require_safe
def public_download(request, pk):
    require_configured()
    from archive.views import public_works
    work = get_object_or_404(public_works(),pk=pk)
    return document_response(work.published_version)


@login_required
@require_safe
def notifications(request):
    if request.user.role == 'READER':
        return redirect('archive:home')
    require_configured()
    page = Paginator(Notification.objects.filter(user=request.user).select_related('work'),20).get_page(request.GET.get('page'))
    return render(request,'research/notifications.html',{'page_obj':page})


@login_required
@require_POST
def notification_read(request, pk):
    if request.user.role == 'READER':
        raise Http404
    require_configured()
    notification = get_object_or_404(Notification,user=request.user,pk=pk)
    Notification.objects.filter(pk=notification.pk,read_at__isnull=True).update(read_at=timezone.now())
    return redirect('research:detail',pk=notification.work_id)


class RecallForm(forms.Form):
    expected_version = forms.UUIDField(widget=forms.HiddenInput)
    confirm = forms.BooleanField(label='Подтверждаю отзыв отправленной версии в черновик')


@login_required
@require_http_methods(['GET', 'POST'])
def recall(request, pk):
    require_configured()
    work = get_object_or_404(private_works(request.user), pk=pk)
    if request.user.role != 'STUDENT' or request.user.pk != work.owner_id or not work.current_version_id:
        raise Http404
    if request.method == 'GET' and work.status != Work.Status.PENDING_REVIEW:
        messages.info(request, 'Отзыв доступен только для работы, ожидающей проверки.')
        return redirect('research:detail', pk=pk)
    form = RecallForm(request.POST or None, initial={'expected_version':work.current_version_id})
    if request.method == 'POST' and form.is_valid():
        try:
            recall_submission(request.user, pk, form.cleaned_data['expected_version'], form.cleaned_data['confirm'])
        except ValidationError as exc:
            form_error(form, exc)
            work.refresh_from_db()
        else:
            messages.success(request, 'Работа отозвана в черновик. Отправленная версия сохранена в истории; можно редактировать и отправить новую версию.')
            return redirect('research:detail', pk=pk)
    return render(request, 'research/recall.html', {'work':work, 'form':form})
