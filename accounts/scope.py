"""Division-scoped permissions, shared by accounts and research workflows."""
from archive.models import Division
from .models import Membership, User


def pending_moderator_requests():
    return Membership.objects.filter(
        user__role=User.Role.STUDENT, user__is_active=True,
        division__is_active=True, division__is_deleted=False, assigned_moderator__isnull=True,
    ).exclude(moderator_request_title='')


def accessible_divisions(user):
    queryset = Division.objects.filter(is_active=True, is_deleted=False)
    if not user.is_authenticated or not user.is_active:
        return queryset.none()
    if user.role == User.Role.CURATOR:
        return queryset
    if user.role not in (User.Role.STUDENT, User.Role.MODERATOR):
        return queryset.none()
    return queryset.filter(memberships__user=user).distinct()


def get_active_division(request):
    queryset = accessible_divisions(request.user)
    selected_id = request.session.get('active_division_id')
    if selected_id is not None:
        try:
            selected_id = int(selected_id)
        except (TypeError, ValueError, OverflowError):
            selected_id = None
        selected = queryset.filter(pk=selected_id).first() if selected_id is not None and 0 < selected_id <= 9223372036854775807 else None
        if selected:
            return selected
        request.session.pop('active_division_id', None)
    choices = list(queryset[:2])
    if len(choices) == 1:
        request.session['active_division_id'] = choices[0].pk
        return choices[0]
    return None


def membership_for(user, division):
    if not user.is_authenticated or not user.is_active or user.role not in (User.Role.STUDENT, User.Role.MODERATOR) or division is None:
        return None
    division_id = getattr(division, 'pk', division)
    return Membership.objects.select_related('division', 'assigned_moderator').filter(user=user, division_id=division_id, division__is_active=True, division__is_deleted=False).first()


def approved_moderator_for(user, division):
    if not user.is_authenticated or not user.is_active or user.role != User.Role.MODERATOR:
        return False
    membership = membership_for(user, division)
    return bool(membership and membership.moderator_status == User.ModeratorStatus.APPROVED)


def assigned_moderator_for(user, division):
    membership = membership_for(user, division)
    if not membership or not membership.assigned_moderator_id:
        return None
    moderator = membership.assigned_moderator
    return moderator if approved_moderator_for(moderator, division) else None
