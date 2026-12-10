"""Serialize hierarchy writes and preserve deterministic sibling positions."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404


def lock_taxonomy():
    from .models import Bootstrap, Division, Section
    Bootstrap.objects.select_for_update().get(pk=1)
    list(Division.objects.select_for_update().order_by('order', 'pk'))
    return list(Section.objects.select_for_update().order_by('division_id', 'order', 'pk'))


def lock_topics(section):
    from .models import Topic
    return list(Topic.objects.select_for_update().filter(section=section).order_by('order', 'pk'))


def sequential_positions(items):
    for position, item in enumerate(items, 1):
        item.order = position
    if items:
        type(items[0]).objects.bulk_update(items, ['order'])


def expected_ids(raw):
    try:
        values = raw.split(',') if raw else []
        if any(not value.isdecimal() or len(value) > 19 for value in values):
            raise ValueError
        ids = [int(value) for value in values]
        if len(ids) != len(set(ids)):
            raise ValueError
        return ids
    except (AttributeError, TypeError, ValueError):
        raise ValidationError('Порядок изменился или данные формы некорректны. Обновите страницу и повторите действие.')


@transaction.atomic
def reorder_taxonomy(model, pk, direction, expected_order):
    from .models import Division, Section, Topic
    sections = lock_taxonomy()
    if model is Division:
        all_items = list(Division.objects.order_by('order', 'pk'))
    elif model is Section:
        target = next((item for item in sections if item.pk == pk and not item.is_deleted and not item.division.is_deleted), None)
        if not target:
            raise Http404
        all_items = [item for item in sections if item.division_id == target.division_id]
    elif model is Topic:
        target = Topic.objects.filter(pk=pk, is_deleted=False, section__is_deleted=False, section__division__is_deleted=False).first()
        if not target:
            raise Http404
        all_items = lock_topics(target.section_id)
    else:
        raise ValueError('Unsupported taxonomy model')
    items = [item for item in all_items if not item.is_deleted]
    retired = [item for item in all_items if item.is_deleted]
    if expected_ids(expected_order) != [item.pk for item in items]:
        raise ValidationError('Порядок уже изменён в другой вкладке. Обновите страницу и повторите действие.')
    if direction not in ('up', 'down'):
        raise ValidationError('Выберите направление перемещения: вверх или вниз.')
    try:
        index = next(index for index, item in enumerate(items) if item.pk == pk)
    except StopIteration:
        raise Http404
    target_index = index - 1 if direction == 'up' else index + 1
    if target_index < 0 or target_index >= len(items):
        raise ValidationError('Элемент уже находится на границе списка. Обновите страницу.')
    items[index], items[target_index] = items[target_index], items[index]
    sequential_positions(items + retired)
