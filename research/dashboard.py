"""Role-specific work lists with one filter and bounded metadata search."""
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_safe

from archive.models import ArchiveSettings, Division
from accounts.scope import get_active_division, assigned_moderator_for, accessible_divisions, membership_for, pending_moderator_requests
from .access import approved_moderator, private_works
from .models import Work, WorkDraft, WithdrawalRequest
from .likes import with_likes, order_by_likes, selected_like_sort


ROLE_TABS = {
    'MODERATOR': (
        ('queue', 'Ожидают проверки', ('PENDING_REVIEW',)),
        ('awaiting_topic', 'Ожидают тему', ('AWAITING_TOPIC',)),
        ('all', 'Все работы', None),
        ('changes_requested', 'На доработке', ('CHANGES_REQUESTED',)),
        ('published', 'Опубликованы', ('PUBLISHED',)),
        ('rejected', 'Отклонены', ('REJECTED',)),
        ('withdrawn', 'Сняты с публикации', ('WITHDRAWN',)),
    ),
    'STUDENT': (
        ('all', 'Все работы', None),
        ('drafts', 'Черновики', ('DRAFT',)),
        ('pending', 'На проверке', ('PENDING_REVIEW',)),
        ('awaiting_topic', 'Ожидают тему', ('AWAITING_TOPIC',)),
        ('changes', 'На доработке', ('CHANGES_REQUESTED',)),
        ('published', 'Опубликованы', ('PUBLISHED',)),
        ('withdrawn', 'Сняты с публикации', ('WITHDRAWN',)),
    ),
    'CURATOR': (
        ('all', 'Все работы', None),
        ('pending', 'На проверке', ('PENDING_REVIEW',)),
        ('awaiting_topic', 'Ожидают тему', ('AWAITING_TOPIC',)),
        ('published', 'Опубликованы', ('PUBLISHED',)),
        ('drafts', 'Черновики', ('DRAFT',)),
        ('changes', 'На доработке', ('CHANGES_REQUESTED',)),
        ('withdrawn', 'Сняты с публикации', ('WITHDRAWN',)),
    ),
}


def selected_filter(request, tabs):
    """Keep bookmarked status links without rendering a second control."""
    by_key = {key: (label, statuses) for key, label, statuses in tabs}
    supplied_view = request.GET.get('view', '')
    if supplied_view in by_key:
        label, statuses = by_key[supplied_view]
        return supplied_view, label, statuses, False, {'view': supplied_view}
    if supplied_view == 'closed' and request.user.role in ('STUDENT', 'CURATOR'):
        return 'all', by_key['all'][0], None, False, {'view': 'all'}
    legacy = request.GET.get('status', '')
    if legacy == 'all':
        return 'all', by_key['all'][0], None, False, {'view': 'all'}
    if legacy in Work.Status.values:
        for key, label, statuses in tabs:
            if statuses and legacy in statuses:
                return key, Work.Status(legacy).label, (legacy,), False, {'status': legacy}
        if legacy in ('REJECTED', 'WITHDRAWN') and request.user.role in ('STUDENT', 'CURATOR'):
            return 'all', Work.Status(legacy).label, (legacy,), False, {'status': legacy}
        return tabs[0][0], 'Недоступный фильтр', (), True, {'status': legacy}
    key, label, statuses = tabs[0]
    return key, label, statuses, False, {'view': key}


def search_metadata(queryset, query, role):
    snapshot_match = Q(current_version__title__icontains=query) | Q(current_version__abstract__icontains=query) | Q(current_version__keywords__icontains=query)
    if role == 'MODERATOR':
        return queryset.filter(snapshot_match)
    editable_status = Q(status__in=('DRAFT', 'CHANGES_REQUESTED'))
    draft_match = Q(draft__title__icontains=query) | Q(draft__abstract__icontains=query) | Q(draft__keywords__icontains=query)
    return queryset.filter((editable_status & draft_match) | (~editable_status & snapshot_match))


def row_metadata(work, role):
    if role != 'MODERATOR' and work.status in ('DRAFT', 'CHANGES_REQUESTED'):
        try:
            return work.draft
        except WorkDraft.DoesNotExist:
            pass
    return work.current_version


@login_required
@require_safe
def index(request):
    if not ArchiveSettings.objects.filter(pk=1).exists():
        raise Http404
    role = request.user.role
    if role == 'READER':
        return redirect('archive:home')
    division = get_active_division(request)
    if role != 'CURATOR' and division is None:
        return redirect('accounts:choose_division')
    if role == 'MODERATOR' and not approved_moderator(request.user, division):
        return render(request, 'accounts/application_status.html', {'active_division': division, 'membership': membership_for(request.user, division), 'available_division_count': accessible_divisions(request.user).count()})
    if role not in ROLE_TABS:
        raise Http404
    tabs = ROLE_TABS[role]
    queryset = private_works(request.user)
    selected_division = request.GET.get('division', '') if role == 'CURATOR' else str(division.pk)
    if selected_division:
        if selected_division.isdecimal() and len(selected_division) < 12:
            queryset = queryset.filter(division_id=int(selected_division))
        else:
            queryset = queryset.none()
    if role == 'MODERATOR':
        # Recalled submissions keep their snapshots but are private drafts again.
        queryset = queryset.exclude(status=Work.Status.DRAFT)
    selected_view, filter_label, statuses, unavailable_filter, params = selected_filter(request, tabs)
    overview = None
    if role == 'CURATOR':
        from accounts.models import Membership
        memberships = Membership.objects.filter(division__is_deleted=False, division__is_active=True)
        people = {
            'applications': memberships.filter(user__role='MODERATOR', moderator_status='PENDING').count(),
            'unassigned': pending_moderator_requests().order_by().values('user_id').distinct().count(),
        }
        works = queryset.aggregate(total=Count('pk'), published=Count('pk', filter=Q(status='PUBLISHED')))
        overview = {**people, **works}
    elif role == 'STUDENT':
        queryset = queryset.annotate(withdrawal_pending=Exists(WithdrawalRequest.objects.filter(
            work_id=OuterRef('pk'), status=WithdrawalRequest.Status.PENDING,
        )))
    if statuses is not None:
        queryset = queryset.filter(status__in=statuses) if statuses else queryset.none()
    raw_query = request.GET.get('q', '').strip()
    query = raw_query[:200]
    if query:
        queryset = search_metadata(queryset, query, role)
    queryset = queryset.select_related('current_version__section', 'current_version__topic', 'owner__assigned_moderator')
    if role != 'MODERATOR':
        queryset = queryset.select_related('draft')
    like_sort = selected_like_sort(request)
    queryset = order_by_likes(with_likes(queryset, request.user, include_visibility=True), like_sort)
    page = Paginator(queryset, 12).get_page(request.GET.get('page'))
    for work in page:
        work.dashboard_metadata = row_metadata(work, role)
        work.dashboard_title = (work.dashboard_metadata.title or 'Исследование без названия') if work.dashboard_metadata else 'Исследование без названия'
    if query:
        params['q'] = query
    if selected_division and role == 'CURATOR':
        params['division'] = selected_division
    params['sort'] = like_sort
    work_tabs = [
        {'key': key, 'label': label, 'query': urlencode({'view': key, 'sort': like_sort, **({'q': query} if query else {}), **({'division': selected_division} if role == 'CURATOR' and selected_division else {})})}
        for key, label, _ in tabs
    ]
    return render(request, 'research/index.html', {
        'page_obj': page, 'work_tabs': work_tabs, 'selected_view': selected_view,
        'filter_label': filter_label, 'query': query, 'querystring': urlencode(params),
        'unavailable_filter': unavailable_filter, 'query_truncated': len(raw_query) > 200,
        'overview': overview, 'available_division_count': accessible_divisions(request.user).count(),
        'working_division': division, 'selected_division': selected_division,
        'division_options': Division.objects.all() if role == 'CURATOR' else (),
        'assigned_moderator': assigned_moderator_for(request.user, division) if role == 'STUDENT' else None,
        'student_membership': membership_for(request.user, division) if role == 'STUDENT' else None,
        'like_sort': like_sort,
    })
