"""The moderator's assignment directory, independent of submitted work."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import OuterRef, Subquery
from django.shortcuts import redirect, render
from django.views.decorators.http import require_safe
from accounts.models import Membership, User
from accounts.scope import get_active_division, approved_moderator_for
from .models import Work
from .services import active_topic


def work_stage(work, uses_topics):
    if work is None:
        return 'Пока нет работы', 'draft'
    if work.status == Work.Status.PENDING_REVIEW and work.current_version_id:
        if uses_topics and not active_topic(work.current_version):
            return 'Нет темы', 'pending_review'
        return 'Готово к публикации', 'pending_review'
    if work.status == Work.Status.PUBLISHED:
        return 'Опубликована', 'published'
    return work.get_status_display(), work.status.lower()


def work_title(work):
    if work.status in (Work.Status.DRAFT, Work.Status.CHANGES_REQUESTED):
        draft = getattr(work, 'draft', None)
        if draft and draft.title.strip():
            return draft.title
    metadata = work.published_version if work.status == Work.Status.PUBLISHED else work.current_version
    return metadata.title.strip() if metadata else ''


@login_required
@require_safe
def assigned_students(request):
    if not request.user.is_active or request.user.role != User.Role.MODERATOR:
        raise PermissionDenied
    division = get_active_division(request)
    if division is None:
        return redirect('accounts:choose_division')
    if not approved_moderator_for(request.user, division):
        raise PermissionDenied
    # Opening the editor reserves an empty draft before the student enters a work.
    latest_work = Work.objects.filter(owner_id=OuterRef('user_id'), division=division).exclude(
        status=Work.Status.DRAFT, draft_revision=1, current_version__isnull=True,
        draft__title='', draft__abstract='', draft__body={}, draft__section__isnull=True,
    ).order_by('-updated_at', 'pk').values('pk')[:1]
    memberships = Membership.objects.filter(
        division=division, assigned_moderator=request.user, user__role=User.Role.STUDENT,
    ).annotate(latest_work_id=Subquery(latest_work)).select_related('user').order_by('user__full_name', 'user_id')
    page = Paginator(memberships, 40).get_page(request.GET.get('page'))
    works = Work.objects.filter(division=division).select_related(
        'draft', 'current_version__topic', 'published_version',
    ).only(
        'status', 'draft__title', 'current_version__title', 'current_version__section',
        'current_version__topic__section', 'current_version__topic__is_active',
        'current_version__topic__is_deleted', 'published_version__title',
    ).in_bulk(membership.latest_work_id for membership in page if membership.latest_work_id)
    for membership in page:
        work = works.get(membership.latest_work_id)
        current_title = work_title(work) if work else ''
        membership.display_work_title = current_title or membership.moderator_request_title
        membership.title_is_planned = not current_title and bool(membership.moderator_request_title)
        membership.stage_label, membership.stage_style = work_stage(work, division.uses_topics)
        membership.review_work_id = work.pk if work and work.current_version_id and work.status != Work.Status.DRAFT else None
        membership.awaiting_review = bool(work and work.current_version_id and work.status == Work.Status.PENDING_REVIEW)
    response = render(request, 'research/moderator_students.html', {
        'working_division': division, 'page_obj': page,
    })
    response['Cache-Control'] = 'private, no-store, max-age=0'
    return response
