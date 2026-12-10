"""Bounded review proposals kept separate from the author's document.

``suggestion`` records immutable positions in the reviewed copy. ``position``
is the current, mapped range in the author's working copy; ordinary edits may
move that range, but must never change the proposed text or the reviewed range.
Positions follow ProseMirror's UTF-16 convention, including container tokens.
"""
from uuid import UUID
import re

from django.core.exceptions import ValidationError


MAX_SUGGESTION_TEXT = 3000
FORBIDDEN_CONTROLS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')


def _error(message='Некорректное предложение правки.'):
    raise ValidationError(message)


def _valid_text(text, *, allow_empty=False):
    if (not isinstance(text, str) or len(text) > MAX_SUGGESTION_TEXT
            or FORBIDDEN_CONTROLS.search(text)
            or (not allow_empty and not text.strip())):
        _error('Текст замечания или правки должен содержать не более 3000 символов.')
    try:
        text.encode('utf-8')
    except UnicodeError:
        _error('Текст правки содержит недопустимый символ.')
    return text


def _range(value):
    if (not isinstance(value, dict) or set(value) != {'from', 'to'}
            or type(value.get('from')) is not int or type(value.get('to')) is not int
            or not 0 <= value['from'] <= value['to'] <= 1000000):
        _error('Положение правки изменилось. Обновите страницу проверки.')
    return {'from': value['from'], 'to': value['to']}


def clean_annotation(item):
    """Clean one regular comment or proposal; callers enforce list/ID limits."""
    if not isinstance(item, dict) or set(item) - {'id', 'text', 'resolved', 'kind', 'suggestion', 'position'}:
        _error('Некорректное замечание к документу.')
    try:
        identity = str(UUID(str(item.get('id'))))
    except (TypeError, ValueError, AttributeError):
        _error('Некорректный идентификатор замечания.')
    text = _valid_text(item.get('text', '')).strip()
    resolved = item.get('resolved', False)
    if not isinstance(resolved, bool):
        _error('Некорректное состояние замечания.')
    result = {'id': identity, 'text': text, 'resolved': resolved}
    if 'kind' not in item:
        if 'suggestion' in item or 'position' in item:
            _error('Для предложения правки необходимо указать его тип.')
        return result
    if item['kind'] != 'suggestion':
        _error('Неизвестный тип замечания.')
    proposal = item.get('suggestion')
    if not isinstance(proposal, dict) or set(proposal) != {'from', 'to', 'text'}:
        _error()
    anchor = _range({key: proposal.get(key) for key in ('from', 'to')})
    replacement = _valid_text(proposal.get('text'), allow_empty=True)
    if anchor['from'] == anchor['to'] and replacement == '':
        _error('Введите текст предложения правки.')
    result.update(kind='suggestion', suggestion={**anchor, 'text': replacement},
                  position=_range(item.get('position', anchor)))
    return result


def _utf16_length(text):
    try:
        return len(text.encode('utf-16-le')) // 2
    except (AttributeError, UnicodeError):
        _error('Документ содержит недопустимый символ.')


def document_positions(body):
    """Return the content size and actual UTF-16 character/node boundaries."""
    positions = {0}

    def visit(node, position=0, root=False):
        kind = node.get('type')
        positions.add(position)
        if kind == 'text':
            for character in node.get('text', ''):
                position += _utf16_length(character)
                positions.add(position)
            return position
        children = node.get('content', [])
        if kind in {'image', 'hardBreak', 'horizontalRule'}:
            positions.add(position + 1)
            return position + 1
        if not root:
            position += 1
            positions.add(position)
        for child in children:
            position = visit(child, position)
        if not root:
            position += 1
            positions.add(position)
        return position

    size = visit(body or {'type': 'doc'}, root=True)
    return size, positions


def validate_suggestion_positions(comments, body):
    """Validate current anchors against a cleaned author draft, including emoji."""
    proposals = [item for item in comments if item.get('kind') == 'suggestion']
    if not proposals:
        return comments
    _, boundaries = document_positions(body)
    for item in proposals:
        # Resolved positions are historical. They may lie beyond a later draft
        # after its author removes paragraphs; pending positions must map now.
        if item.get('resolved'):
            continue
        position = _range(item.get('position'))
        if position['from'] not in boundaries or position['to'] not in boundaries:
            _error('Фрагмент правки недоступен. Обновите страницу или восстановите копию проверки.')
    return comments


def validate_suggestions(comments, source):
    """Validate a moderator's proposals against the immutable reviewed body."""
    _, boundaries = document_positions(source)
    for item in comments:
        if item.get('kind') != 'suggestion':
            continue
        anchor = {key: item['suggestion'][key] for key in ('from', 'to')}
        if (item.get('resolved') or item.get('position') != anchor
                or anchor['from'] not in boundaries or anchor['to'] not in boundaries):
            _error('Предложение правки должно относиться к исходному тексту проверки.')
    return comments


def annotation_quote(body, item):
    """A short escaped-by-template quote for a saved review proposal."""
    if item.get('kind') != 'suggestion':
        return ''
    anchor = item.get('position') or item.get('suggestion', {})
    start, end = anchor.get('from', 0), anchor.get('to', 0)
    if start == end:
        return 'Вставка текста'
    parts = []

    def visit(node, position=0, root=False):
        kind = node.get('type')
        if kind == 'text':
            for character in node.get('text', ''):
                length = _utf16_length(character)
                if start <= position and position + length <= end:
                    parts.append(character)
                position += length
            return position
        if kind in {'image', 'hardBreak', 'horizontalRule'}:
            if start <= position < end:
                parts.append(' [Изображение] ' if kind == 'image' else '\n')
            return position + 1
        if not root:
            position += 1
        for child in node.get('content', []):
            position = visit(child, position)
        if not root:
            if start < position < end and kind in {'paragraph', 'heading', 'codeBlock'}:
                parts.append('\n')
            position += 1
        return position

    visit(body or {'type': 'doc'}, root=True)
    return ''.join(parts).strip()[:300] or 'Выбранный фрагмент'
