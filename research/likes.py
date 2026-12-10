"""Shared counts, deterministic popularity ordering, and serialized writes."""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import BooleanField, Count, Exists, F, IntegerField, OuterRef, Subquery, Value
from django.db.models.functions import Coalesce
from django.http import Http404

from .likes_models import WorkLike


def selected_like_sort(request):
    return 'likes_asc' if request.GET.get('sort') == 'likes_asc' else 'likes_desc'


def with_likes(queryset, user=None, *, include_visibility=False):
    counts = WorkLike.objects.filter(work_id=OuterRef('pk')).order_by().values('work_id').annotate(total=Count('pk')).values('total')
    expressions = {'like_count': Coalesce(Subquery(counts, output_field=IntegerField()), Value(0))}
    if user is not None and user.is_authenticated and user.is_active:
        expressions['viewer_liked'] = Exists(WorkLike.objects.filter(work_id=OuterRef('pk'), user_id=user.pk))
    else:
        expressions['viewer_liked'] = Value(False, output_field=BooleanField())
    if include_visibility:
        from archive.views import public_works
        expressions['like_allowed'] = Exists(public_works().filter(pk=OuterRef('pk')))
    else:
        expressions['like_allowed'] = Value(True, output_field=BooleanField())
    return queryset.annotate(**expressions)


def order_by_likes(queryset, sort='likes_desc'):
    # Equal counts remain stable across requests and pagination, including drafts.
    direction = 'like_count' if sort == 'likes_asc' else '-like_count'
    return queryset.order_by(direction, F('published_at').desc(nulls_last=True), '-created_at', '-pk')


@transaction.atomic
def set_work_like(actor, work_pk, liked):
    from .models import Work
    from archive.views import public_works
    if type(liked) is not bool:
        raise ValueError('Укажите, нужно ли поставить лайк.')
    User = get_user_model()
    if not actor.is_authenticated:
        raise PermissionDenied('Войдите в учётную запись.')
    # Re-read active state rather than trusting a session object or a supplied ID.
    try:
        actor = User.objects.get(pk=actor.pk, is_active=True)
    except User.DoesNotExist:
        raise PermissionDenied('Учётная запись недоступна.')
    try:
        work = Work.objects.select_for_update().get(pk=work_pk)
    except Work.DoesNotExist:
        raise Http404
    if not public_works().filter(pk=work.pk).exists():
        raise Http404
    if liked:
        WorkLike.objects.get_or_create(work=work, user=actor)
    else:
        WorkLike.objects.filter(work=work, user=actor).delete()
    return {'liked': liked, 'count': WorkLike.objects.filter(work=work).count()}

