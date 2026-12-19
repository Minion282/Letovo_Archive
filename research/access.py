"""Authorization always uses the membership of the work's archive division."""
from django.db.models import Exists, OuterRef, Q
from .models import Work


def assignment_metadata(work):
    return work.current_version if work.status in (Work.Status.PENDING_REVIEW, Work.Status.AWAITING_TOPIC) else work.draft


def works_for_assignment(student, division):
    draft_statuses = (Work.Status.DRAFT, Work.Status.CHANGES_REQUESTED)
    open_draft = Q(status__in=draft_statuses, draft__section__is_active=True,
                   draft__section__is_deleted=False) & ~Q(draft__title='')
    open_submission = Q(status__in=(Work.Status.PENDING_REVIEW, Work.Status.AWAITING_TOPIC), current_version__section__is_active=True,
                        current_version__section__is_deleted=False) & ~Q(current_version__title='')
    return Work.objects.filter(owner=student, division=division).filter(open_draft | open_submission).select_related(
        'draft__section', 'current_version__section',
    )


def approved_moderator(user, division=None):
    if not user.is_authenticated or not user.is_active or user.role != 'MODERATOR':
        return False
    from accounts.models import Membership
    memberships = Membership.objects.filter(user=user, moderator_status='APPROVED', division__is_active=True, division__is_deleted=False)
    if division is not None:
        memberships = memberships.filter(division=division)
    return memberships.exists()


def private_works(user):
    queryset = Work.objects.select_related('owner', 'division', 'current_version', 'published_version')
    if not user.is_authenticated or not user.is_active:
        return queryset.none()
    if user.role == 'CURATOR':
        return queryset
    if user.role == 'STUDENT':
        return queryset.filter(owner=user)
    if user.role == 'MODERATOR':
        from accounts.models import Membership
        assignment = Membership.objects.filter(user_id=OuterRef('owner_id'), division_id=OuterRef('division_id'), assigned_moderator=user)
        permission = Membership.objects.filter(user=user, division_id=OuterRef('division_id'), moderator_status='APPROVED', division__is_active=True, division__is_deleted=False)
        return queryset.filter(Exists(assignment), Exists(permission), current_version__isnull=False).exclude(status=Work.Status.DRAFT)
    return queryset.none()


def can_edit(user, work):
    if not (user.is_authenticated and user.is_active):
        return False
    if user.role == 'CURATOR':
        return True
    if not (work.owner_id == user.pk and user.role == 'STUDENT'
            and work.status in (Work.Status.DRAFT, Work.Status.CHANGES_REQUESTED)
            and work.division.is_active and not work.division.is_deleted):
        return False
    from accounts.scope import membership_for
    return membership_for(user, work.division) is not None


def can_delete(user, work):
    return bool(user.is_authenticated and user.is_active and (
        user.role == 'CURATOR' or (user.role == 'STUDENT' and work.owner_id == user.pk
                                  and work.status != Work.Status.PUBLISHED)))


def can_request_withdrawal(user, work):
    return bool(user.is_authenticated and user.is_active and user.role == 'STUDENT'
                and work.owner_id == user.pk and work.status == Work.Status.PUBLISHED)


def can_moderate(user, work):
    if not approved_moderator(user, work.division):
        return False
    from accounts.models import Membership
    return Membership.objects.filter(user=work.owner, division=work.division, assigned_moderator=user).exists()


def can_publish_approved(user, work):
    return work.division.is_active and not work.division.is_deleted and (
        (user.is_authenticated and user.is_active and user.role == 'CURATOR') or can_moderate(user, work)
    )
