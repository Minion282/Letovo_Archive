"""The moderator's assignment directory, independent of submitted work."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.views.decorators.http import require_safe
from accounts.models import Membership, User
from accounts.scope import get_active_division, approved_moderator_for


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
    memberships = Membership.objects.filter(
        division=division, assigned_moderator=request.user, user__role=User.Role.STUDENT,
    ).select_related('user', 'planned_section', 'planned_topic__section').order_by('user__full_name', 'user_id')
    page = Paginator(memberships, 40).get_page(request.GET.get('page'))
    response = render(request, 'research/moderator_students.html', {
        'working_division': division, 'page_obj': page,
    })
    response['Cache-Control'] = 'private, no-store, max-age=0'
    return response
