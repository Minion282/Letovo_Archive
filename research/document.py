"""Canonical, bounded document JSON and generated HTML for the local editor."""
import copy
import json
import re
from urllib.parse import urlsplit
from uuid import UUID

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils.html import escape, format_html, format_html_join
from django.utils.safestring import mark_safe

MAX_DOCUMENT_BYTES = 1024 * 1024
MAX_DOCUMENT_NODES = 5000
MAX_DOCUMENT_TEXT = 200000
MAX_DOCUMENT_DEPTH = 24
MAX_DOCUMENT_IMAGES = 100
MAX_COMMENTS = 100
FORBIDDEN_CONTROLS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')
BLOCK_TYPES = {'paragraph', 'heading', 'blockquote', 'bulletList', 'orderedList', 'listItem', 'horizontalRule', 'codeBlock', 'taskList', 'taskItem', 'table', 'tableRow', 'tableCell', 'tableHeader'}
MARK_TYPES = {'bold', 'italic', 'underline', 'strike', 'link', 'comment', 'textStyle', 'code'}
FONT_FAMILIES = {'Manrope', 'Arial', 'Georgia', 'Times New Roman', 'Courier New'}
FONT_SIZES = {10, 12, 14, 16, 18, 20, 24, 28, 32, 36, 40}
LINE_HEIGHTS = {'1', '1.15', '1.5', '2'}
CONTAINER_TYPES = {'doc', 'paragraph', 'heading', 'blockquote', 'bulletList', 'orderedList', 'listItem', 'codeBlock', 'taskList', 'taskItem', 'table', 'tableRow', 'tableCell', 'tableHeader'}


def _error(message='Некорректная структура документа.'):
    raise ValidationError(message)


def _identifier(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        _error('Некорректный идентификатор изображения или замечания.')


def _decode(value, fallback):
    if value in (None, ''):
        return copy.deepcopy(fallback)
    if isinstance(value, str):
        try:
            encoded_size = len(value.encode('utf-8'))
        except UnicodeError:
            _error('Документ содержит недопустимый символ.')
        if encoded_size > MAX_DOCUMENT_BYTES:
            _error('Документ слишком большой. Уменьшите объём текста.')
        try:
            return json.loads(value)
        except (ValueError, TypeError, RecursionError):
            _error('Не удалось прочитать документ. Обновите страницу и повторите попытку.')
    return value


def clean_annotations(value):
    value = _decode(value, [])
    if not isinstance(value, list) or len(value) > MAX_COMMENTS:
        _error('Допускается не более 100 замечаний к документу.')
    from .suggestions import clean_annotation
    result = []
    seen = set()
    for item in value:
        cleaned = clean_annotation(item)
        if cleaned['id'] in seen:
            _error('Замечания должны иметь уникальные идентификаторы.')
        seen.add(cleaned['id'])
        result.append(cleaned)
    return result


def _safe_link(value):
    if not isinstance(value, str) or len(value) > 2048 or any(ord(char) < 32 for char in value):
        _error('Некорректная ссылка в документе.')
    value = value.strip()
    try:
        parsed = urlsplit(value)
    except ValueError:
        _error('Некорректная ссылка в документе.')
    if parsed.scheme.lower() not in {'https', 'http', 'mailto'} or (parsed.scheme.lower() in {'http', 'https'} and not parsed.netloc):
        _error('Ссылки в документе должны использовать http, https или mailto.')
    return value


def _validate_table_shape(table):
    rows = table.get('content', [])
    if not 1 <= len(rows) <= 20:
        _error('В таблице должно быть от 1 до 20 строк.')
    occupied = set()
    columns = None
    for row_index, row in enumerate(rows):
        column = 0
        for cell in row.get('content', []):
            while (row_index, column) in occupied:
                column += 1
            attrs = cell.get('attrs', {})
            colspan, rowspan = attrs.get('colspan', 1), attrs.get('rowspan', 1)
            if column + colspan > 20 or row_index + rowspan > len(rows):
                _error('В таблице допускается не более 20 столбцов; объединённая ячейка не должна выходить за её границы.')
            for target_row in range(row_index, row_index + rowspan):
                for target_column in range(column, column + colspan):
                    position = (target_row, target_column)
                    if position in occupied:
                        _error('Объединённые ячейки таблицы пересекаются.')
                    occupied.add(position)
            column += colspan
        row_width = max((col + 1 for row_number, col in occupied if row_number == row_index), default=0)
        if columns is None:
            columns = row_width
        if not columns or row_width != columns or any((row_index, col) not in occupied for col in range(columns)):
            _error('Строки таблицы должны содержать одинаковое количество столбцов.')


def clean_document(value, work=None, allow_comments=True, annotations=None, *, require_comment_anchors=True):
    value = _decode(value, {})
    if value == {}:
        return {'type': 'doc', 'content': []}
    if not isinstance(value, dict):
        _error()
    try:
        if len(json.dumps(value, ensure_ascii=False).encode('utf-8')) > MAX_DOCUMENT_BYTES:
            _error('Документ слишком большой. Уменьшите объём текста.')
    except (TypeError, ValueError, RecursionError, UnicodeError):
        _error()
    counter = {'nodes': 0, 'text': 0, 'images': [], 'cells': 0}
    comment_ids = set()

    def visit(node, depth=0, parent=None):
        counter['nodes'] += 1
        if depth > MAX_DOCUMENT_DEPTH or counter['nodes'] > MAX_DOCUMENT_NODES:
            _error('Документ содержит слишком много вложенных элементов.')
        if not isinstance(node, dict) or set(node) - {'type', 'attrs', 'content', 'text', 'marks'}:
            _error()
        kind = node.get('type')
        if not isinstance(kind, str) or kind not in CONTAINER_TYPES | {'text', 'image', 'hardBreak', 'horizontalRule'}:
            _error('Документ содержит неподдерживаемый элемент.')
        if (parent is None and kind != 'doc') or (parent is not None and kind == 'doc'):
            _error()
        if parent in {'paragraph', 'heading'} and kind not in {'text', 'image', 'hardBreak'}:
            _error()
        if parent in {'bulletList', 'orderedList'} and kind != 'listItem':
            _error()
        if parent == 'taskList' and kind != 'taskItem':
            _error()
        if parent == 'table' and kind != 'tableRow':
            _error()
        if parent == 'tableRow' and kind not in {'tableCell', 'tableHeader'}:
            _error()
        if parent == 'codeBlock' and kind != 'text':
            _error()
        if parent in {'doc', 'blockquote', 'listItem', 'taskItem', 'tableCell', 'tableHeader'} and kind not in BLOCK_TYPES | {'image'}:

            _error()
        if kind in {'listItem', 'taskItem', 'tableRow', 'tableCell', 'tableHeader'} and parent not in ({'bulletList','orderedList'} if kind == 'listItem' else {'taskList'} if kind == 'taskItem' else {'table'} if kind == 'tableRow' else {'tableRow'}):
            _error()
        attrs = node.get('attrs') or {}
        if not isinstance(attrs, dict):
            _error()
        result = {'type': kind}
        allowed_attrs = set()
        canonical_attrs = {}
        if kind in {'paragraph', 'heading'}:
            allowed_attrs.update({'textAlign', 'lineHeight'})
            if attrs.get('lineHeight') is not None:
                line_height = str(attrs['lineHeight'])
                if line_height not in LINE_HEIGHTS:
                    _error('Выберите межстрочный интервал из списка.')
                canonical_attrs['lineHeight'] = line_height
            if 'textAlign' in attrs and attrs['textAlign'] is not None:
                if not isinstance(attrs['textAlign'], str) or attrs['textAlign'] not in {'left', 'center', 'right', 'justify'}:
                    _error('Неизвестное выравнивание текста.')
                canonical_attrs['textAlign'] = attrs['textAlign']
        if kind == 'heading':
            allowed_attrs.add('level')
            level = attrs.get('level', 2)
            if type(level) is not int or level not in (1, 2, 3, 4, 5, 6):
                _error('Допустимы заголовки от первого до шестого уровня.')
            canonical_attrs['level'] = level
        elif kind == 'orderedList':
            allowed_attrs.update({'start', 'type'})
            list_type = attrs.get('type')
            if list_type is not None:
                if not isinstance(list_type, str) or list_type not in {'1', 'a', 'A', 'i', 'I'}:
                    _error('Неизвестный вид нумерации списка.')
                canonical_attrs['type'] = list_type
            start = attrs.get('start', 1)
            if type(start) is not int or not 1 <= start <= 99999:
                _error()
            canonical_attrs['start'] = start
        elif kind == 'codeBlock':
            allowed_attrs.add('language')
            language = attrs.get('language')
            if language is not None:
                if not isinstance(language, str) or not re.fullmatch(r'[A-Za-z0-9_+.-]{1,40}', language):
                    _error('Некорректное обозначение языка кода.')
                canonical_attrs['language'] = language
        elif kind == 'taskItem':
            allowed_attrs.add('checked')
            checked = attrs.get('checked', False)
            if not isinstance(checked, bool):
                _error()
            canonical_attrs['checked'] = checked
        elif kind == 'table':
            allowed_attrs.update({'width', 'widthUnit', 'align'})
            width, unit, alignment = attrs.get('width'), attrs.get('widthUnit'), attrs.get('align')
            if unit is not None and unit not in ('%', 'px'):
                _error('Неизвестная единица ширины таблицы.')
            if width is not None:
                minimum, maximum = (10, 100) if unit == '%' else (120, 1200)
                if type(width) is not int or not minimum <= width <= maximum:
                    _error('Ширина таблицы должна быть от 10 до 100 процентов или от 120 до 1200 пикселей.')
                canonical_attrs.update({'width': width, 'widthUnit': unit or 'px'})
            if alignment is not None:
                if alignment not in ('left', 'center', 'right'):
                    _error('Неизвестное положение таблицы.')
                canonical_attrs['align'] = alignment
        elif kind in {'tableCell', 'tableHeader'}:
            counter['cells'] += 1
            if counter['cells'] > 400:
                _error('Таблица слишком большая: не более 400 ячеек в документе.')
            allowed_attrs.update({'colspan', 'rowspan', 'colwidth', 'align'})
            alignment = attrs.get('align')
            if alignment is not None:
                if alignment not in ('left', 'center', 'right', 'justify'):
                    _error('Некорректное выравнивание ячейки.')
                canonical_attrs['align'] = alignment
            for attribute in ('colspan', 'rowspan'):
                number = attrs.get(attribute, 1)
                if type(number) is not int or not 1 <= number <= 20:
                    _error('Объединение ячеек ограничено двадцатью строками или столбцами.')
                canonical_attrs[attribute] = number
            widths = attrs.get('colwidth')
            if widths is not None:
                if not isinstance(widths, list) or len(widths) != canonical_attrs['colspan'] or any(type(number) is not int or not 40 <= number <= 1200 for number in widths):
                    _error('Некорректная ширина столбцов.')
                canonical_attrs['colwidth'] = widths
        elif kind == 'image':
            allowed_attrs = {'id', 'src', 'alt', 'title', 'commentIds', 'width', 'float', 'layout'}
            identity = _identifier(attrs.get('id'))
            counter['images'].append(identity)
            if len(counter['images']) > MAX_DOCUMENT_IMAGES:
                _error('В одном документе допускается не более 100 изображений.')
            canonical_attrs = {'id': identity}
            if attrs.get('layout') is not None:
                layout = attrs['layout']
                if not isinstance(layout, str) or layout not in {'wrap', 'block'}:
                    _error('Выберите обтекание текстом или текст сверху и снизу.')
                canonical_attrs['layout'] = layout
            if attrs.get('width') is not None:
                width = attrs['width']
                if type(width) is not int or not 120 <= width <= 1200:
                    _error('Ширина изображения должна быть от 120 до 1200 пикселей.')
                canonical_attrs['width'] = width
            if attrs.get('float') is not None:
                floating = attrs['float']
                if not isinstance(floating, str) or floating not in {'left', 'right'}:
                    _error('Выберите размещение изображения из списка.')
                canonical_attrs['float'] = floating
            if work is not None:
                canonical_attrs['src'] = reverse('research:document_image', args=[getattr(work, 'pk', work), identity])
            for name in ('alt', 'title'):
                text = attrs.get(name, '') or ''
                if not isinstance(text, str) or len(text) > 500 or FORBIDDEN_CONTROLS.search(text):
                    _error('Подпись изображения должна содержать не более 500 символов.')
                canonical_attrs[name] = text
            image_comments = attrs.get('commentIds', [])
            if not isinstance(image_comments, list) or len(image_comments) > MAX_COMMENTS:
                _error()
            image_comments = list(dict.fromkeys(_identifier(item) for item in image_comments))
            if image_comments and not allow_comments:
                _error('Замечания к этому документу недоступны.')
            if image_comments:
                canonical_attrs['commentIds'] = image_comments
                comment_ids.update(image_comments)
        if set(attrs) - allowed_attrs:
            _error('Документ содержит неподдерживаемые атрибуты.')
        if parent == 'codeBlock' and any(mark.get('type') != 'comment' for mark in node.get('marks', []) if isinstance(mark, dict)):
            _error('В блоке кода доступен только обычный текст и замечания.')
        if canonical_attrs:
            result['attrs'] = canonical_attrs
        if kind == 'text':
            text = node.get('text')
            if not isinstance(text, str) or not text or FORBIDDEN_CONTROLS.search(text):
                _error()
            counter['text'] += len(text)
            if counter['text'] > MAX_DOCUMENT_TEXT:
                _error('В документе допускается не более 200 000 символов.')
            result['text'] = text
        elif 'text' in node:
            _error()
        marks = node.get('marks', [])
        if not isinstance(marks, list) or len(marks) > 10 or (marks and kind not in {'text', 'image', 'hardBreak'}):
            _error()
        clean_marks = []
        seen_marks = set()
        for mark in marks:
            if not isinstance(mark, dict) or set(mark) - {'type', 'attrs'} or not isinstance(mark.get('type'), str) or mark.get('type') not in MARK_TYPES:
                _error('Документ содержит неподдерживаемое форматирование.')
            name = mark['type']
            mark_attrs = mark.get('attrs') or {}
            if not isinstance(mark_attrs, dict):
                _error()
            clean_mark = {'type': name}
            identity = None
            if name == 'link':
                if set(mark_attrs) - {'href'}:
                    _error()
                clean_mark['attrs'] = {'href': _safe_link(mark_attrs.get('href'))}
            elif name == 'textStyle':
                if set(mark_attrs) - {'fontFamily', 'fontSize', 'color'}:
                    _error('Документ содержит неподдерживаемые параметры текста.')
                style_attrs = {}
                if mark_attrs.get('fontFamily') is not None:
                    family = mark_attrs['fontFamily']
                    if not isinstance(family, str) or family not in FONT_FAMILIES:
                        _error('Выберите шрифт из списка.')
                    style_attrs['fontFamily'] = family
                if mark_attrs.get('fontSize') is not None:
                    size = mark_attrs['fontSize']
                    if isinstance(size, str) and re.fullmatch(r'\d+(?:px)?', size):
                        size = int(size.removesuffix('px'))
                    if type(size) is not int or size not in FONT_SIZES:
                        _error('Выберите размер шрифта из списка.')
                    style_attrs['fontSize'] = size
                if mark_attrs.get('color') is not None:
                    color = mark_attrs['color']
                    if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
                        _error('Выберите цвет текста в формате #rrggbb.')
                    style_attrs['color'] = color.lower()
                if not style_attrs:
                    continue
                clean_mark['attrs'] = style_attrs
            elif name == 'comment':
                if not allow_comments or set(mark_attrs) - {'id'}:
                    _error('Замечания к этому документу недоступны.')
                identity = _identifier(mark_attrs.get('id'))
                clean_mark['attrs'] = {'id': identity}
                comment_ids.add(identity)
            elif mark_attrs:
                _error()
            key = (name, identity)
            if key in seen_marks:
                _error('Документ содержит повторяющееся форматирование.')
            seen_marks.add(key)
            clean_marks.append(clean_mark)
        if clean_marks:
            result['marks'] = sorted(clean_marks, key=lambda item: (item['type'], item.get('attrs', {}).get('id', '')))
        content = node.get('content', [])
        if not isinstance(content, list) or (content and kind not in CONTAINER_TYPES):
            _error()
        if kind in CONTAINER_TYPES:
            result['content'] = [visit(child, depth + 1, kind) for child in content]
            if kind == 'table':
                _validate_table_shape(result)
            if kind in {'table', 'tableRow', 'tableCell', 'tableHeader', 'taskItem'} and not result['content']:
                _error('Пустой контейнер таблицы или списка недопустим.')
        elif 'content' in node:
            _error()
        return result

    result = visit(value)
    if counter['images']:
        if work is None:
            _error('Сначала сохраните черновик, затем добавьте изображения.')
        from .models import WorkImage
        expected = set(counter['images'])
        actual = set(str(item) for item in WorkImage.objects.filter(work_id=getattr(work, 'pk', work), pk__in=expected).values_list('pk', flat=True))
        if actual != expected:
            _error('Изображение недоступно или принадлежит другой работе.')
    if annotations is not None:
        clean_comments = clean_annotations(annotations)
        known = {item['id'] for item in clean_comments}
        active = {item['id'] for item in clean_comments if not item['resolved'] and item.get('kind') != 'suggestion'}
        if not comment_ids <= known or (require_comment_anchors and not active <= comment_ids):
            _error('Замечание должно быть связано с выделенным текстом или изображением.')
        resolved = {item['id'] for item in clean_comments if item['resolved']}
        if comment_ids & resolved:
            result = remove_comment_ids(result, resolved)
        from .suggestions import validate_suggestion_positions
        validate_suggestion_positions(clean_comments, result)
    return result


def remove_comment_ids(body, identities):
    result = copy.deepcopy(body)
    def visit(node):
        if 'marks' in node:
            node['marks'] = [mark for mark in node['marks'] if mark.get('type') != 'comment' or mark.get('attrs', {}).get('id') not in identities]
            if not node['marks']:
                del node['marks']
        attrs = node.get('attrs', {})
        if 'commentIds' in attrs:
            attrs['commentIds'] = [identity for identity in attrs['commentIds'] if identity not in identities]
            if not attrs['commentIds']:
                del attrs['commentIds']
        for child in node.get('content', []):
            visit(child)
    visit(result)
    return result


def strip_comments(body):
    identities = set()
    def collect(node):
        for mark in node.get('marks', []):
            if mark.get('type') == 'comment':
                identities.add(mark.get('attrs', {}).get('id'))
        identities.update(node.get('attrs', {}).get('commentIds', []))
        for child in node.get('content', []):
            collect(child)
    result = copy.deepcopy(body or {'type':'doc', 'content':[]})
    collect(result)
    result = remove_comment_ids(result, identities)
    def merge(node):
        children = []
        for child in node.get('content', []):
            merge(child)
            if children and child.get('type') == 'text' and children[-1].get('type') == 'text' and child.get('marks', []) == children[-1].get('marks', []):
                children[-1]['text'] += child['text']
            else:
                children.append(child)
        if 'content' in node:
            node['content'] = children
    merge(result)
    return result


def document_image_ids(body):
    result = set()
    def visit(node):
        if not isinstance(node, dict):
            return
        if node.get('type') == 'image':
            try:
                result.add(_identifier(node.get('attrs', {}).get('id')))
            except ValidationError:
                pass
        for child in node.get('content', []):
            visit(child)
    visit(body or {})
    return result


def has_document_content(body):
    def present(node):
        if not isinstance(node, dict):
            return False
        return (node.get('type') == 'image' or (node.get('type') == 'text' and bool(node.get('text', '').strip())) or any(present(child) for child in node.get('content', [])))
    return present(body or {})


def validate_review(body, annotations, source, work=None):
    comments = clean_annotations(annotations)
    if any(item['resolved'] for item in comments):
        _error('Новые замечания модератора должны оставаться невыполненными до исправлений автора.')
    source = clean_document(source, work=work)
    document = clean_document(body, work=work, annotations=comments)
    # The editor gives a file-only legacy document one empty paragraph. Use
    # that same, content-free coordinate space for its first text proposal.
    # Non-empty source documents still use their immutable original positions.
    suggestion_source = source
    if not source.get('content') and document == {'type': 'doc', 'content': [{'type': 'paragraph', 'content': []}]}:
        suggestion_source = document
    from .suggestions import validate_suggestions
    validate_suggestions(comments, suggestion_source)
    if strip_comments(document) != strip_comments(source) and (has_document_content(document) or has_document_content(source)):
        _error('Модератор может добавлять замечания к выделению, но не изменять текст, форматирование и изображения автора.')
    return document, comments


def render_document(body, work=None, annotations=None):
    # A corrected draft may no longer contain a fragment removed by its author.
    # The pending comment remains in the sidebar and still blocks submission.
    body = clean_document(body, work=work, annotations=annotations, require_comment_anchors=False)
    tags = {'doc':'div', 'paragraph':'p', 'heading':'h2', 'blockquote':'blockquote', 'bulletList':'ul', 'orderedList':'ol', 'listItem':'li', 'codeBlock':'pre', 'taskList':'ul', 'taskItem':'li', 'table':'table', 'tableRow':'tr', 'tableCell':'td', 'tableHeader':'th'}
    mark_tags = {'bold':'strong', 'italic':'em', 'underline':'u', 'strike':'s', 'code':'code'}
    def render(node):
        kind = node['type']
        if kind == 'text':
            html = escape(node['text'])
        elif kind == 'image':
            attrs = node['attrs']
            comments = ' '.join(attrs.get('commentIds', []))
            image_style = f"width:{attrs['width']}px;" if attrs.get('width') else ''
            layout = attrs.get('layout') or ('wrap' if attrs.get('float') else 'block')
            floating = (attrs.get('float') or 'left') if layout == 'wrap' else None
            image_class = f'document-image image-layout-{layout}' + (f" float-{floating}" if floating else '')
            html = format_html('<img src="{}" alt="{}" title="{}" loading="lazy" data-image-id="{}" data-comment-ids="{}" data-image-layout="{}" data-image-wrap="{}" class="{}" style="{}">', attrs.get('src', ''), attrs.get('alt', ''), attrs.get('title', ''), attrs['id'], comments, layout, floating or 'none', image_class, image_style)
        elif kind == 'hardBreak':
            html = mark_safe('<br>')
        elif kind == 'horizontalRule':
            html = mark_safe('<hr>')
        else:
            tag = f"h{node.get('attrs', {}).get('level', 2)}" if kind == 'heading' else tags[kind]
            inside = format_html_join('', '{}', ((render(child),) for child in node.get('content', [])))
            extra = ''
            attrs = node.get('attrs', {})
            if kind == 'codeBlock':
                language = attrs.get('language', '')
                inside = format_html('<code{}>{}</code>', format_html(' class="language-{}"', language) if language else '', inside)
            elif kind == 'taskList':
                extra = ' class="document-task-list"'
            elif kind == 'taskItem':
                extra = format_html(' class="document-task-item" data-checked="{}"', 'true' if attrs['checked'] else 'false')
                inside = format_html('<span class="document-task-indicator" aria-label="{}">{}</span><div>{}</div>', 'Выполнено' if attrs['checked'] else 'Не выполнено', '☑' if attrs['checked'] else '☐', inside)
            elif kind == 'table':
                widths = []
                for cell in node.get('content', [{}])[0].get('content', []):
                    cell_attrs = cell.get('attrs', {})
                    widths.extend(cell_attrs.get('colwidth') or [120] * cell_attrs.get('colspan', 1))
                total = sum(widths)
                colgroup = format_html_join('', '<col style="width:{}px">', ((width,) for width in widths))
                inside = format_html('<colgroup>{}</colgroup><tbody>{}</tbody>', colgroup, inside)
                alignment = attrs.get('align', 'left')
                width, unit = total, 'px'
                extra = format_html(' data-table-align="{}" data-table-width="{}" data-table-unit="{}" style="width:{}{};margin-left:{};margin-right:{}"', alignment, width, unit, width, unit, '0' if alignment == 'left' else 'auto', '0' if alignment == 'right' else 'auto')
            elif kind in {'tableCell', 'tableHeader'}:
                extra = format_html(' colspan="{}" rowspan="{}"{}', attrs['colspan'], attrs['rowspan'], format_html(' style="text-align:{};"',attrs['align']) if attrs.get('align') else '')
            elif kind == 'orderedList':
                start = attrs.get('start', 1)
                extra = format_html(' start="{}"{} style="counter-reset: document-list {};"', start, format_html(' type="{}"', attrs['type']) if attrs.get('type') else '', start - 1)
            elif kind in {'paragraph', 'heading'}:
                alignment = f"align-{attrs['textAlign']}" if attrs.get('textAlign') else ''
                line_style = f"line-height:{attrs['lineHeight']};" if attrs.get('lineHeight') else ''
                if alignment or line_style:
                    extra = format_html(' class="{}" style="{}"', alignment, line_style)
            html = format_html('<{}{}>{}</{}>', mark_safe(tag), mark_safe(extra), inside, mark_safe(tag))
            if kind == 'table':
                html = format_html('<div class="tableWrapper">{}</div>', html)
        for mark in reversed(node.get('marks', [])):
            kind = mark['type']
            if kind in mark_tags:
                tag = mark_tags[kind]
                html = format_html('<{}>{}</{}>', mark_safe(tag), html, mark_safe(tag))
            elif kind == 'link':
                html = format_html('<a href="{}" rel="noopener noreferrer">{}</a>', mark['attrs']['href'], html)
            elif kind == 'textStyle':
                attrs = mark['attrs']
                family_class = {'Manrope':'font-manrope', 'Arial':'font-arial', 'Georgia':'font-georgia', 'Times New Roman':'font-times', 'Courier New':'font-courier'}.get(attrs.get('fontFamily'), '')
                style = (f"font-size:{attrs['fontSize']}px;" if attrs.get('fontSize') else '') + (f"color:{attrs['color']};" if attrs.get('color') else '')
                html = format_html('<span class="{}" style="{}">{}</span>', family_class, style, html)
            elif kind == 'comment':
                html = format_html('<mark data-comment-id="{}">{}</mark>', mark['attrs']['id'], html)
        return html
    return render(body)


def document_widget_context(form, work=None, mode='edit'):
    fallback_body = getattr(getattr(form, 'instance', None), 'body', None)
    if fallback_body is None:
        fallback_body = getattr(form, 'source', {})
    fallback_comments = getattr(getattr(form, 'instance', None), 'annotations', [])
    try:
        comments = clean_annotations(form['document_comments'].value() or [])
        body = clean_document(form['document_body'].value() or {}, work=work, annotations=comments,
                              require_comment_anchors=mode == 'review')
    except ValidationError:
        comments = clean_annotations(fallback_comments)
        body = clean_document(fallback_body or {}, work=work, annotations=comments,
                              require_comment_anchors=mode == 'review')
    return {'document_initial': {'body': body, 'comments': comments}, 'document_mode':mode, 'document_image_upload_url':reverse('research:upload_image', args=[work.pk]) if work and mode == 'edit' else '', 'document_field_body':form['document_body'], 'document_field_comments':form['document_comments']}


def document_plain_text(body):
    lines = []
    def visit(node):
        if not isinstance(node, dict):
            return
        if node.get('type') == 'text':
            lines.append(node.get('text', ''))
        elif node.get('type') == 'hardBreak':
            lines.append('\n')
        for child in node.get('content', []):
            visit(child)
        if node.get('type') in {'paragraph', 'heading', 'blockquote', 'listItem'}:
            lines.append('\n')
    visit(body or {})
    return ''.join(lines).strip('\n')


def plain_document(text):
    if len(text) > MAX_DOCUMENT_TEXT or FORBIDDEN_CONTROLS.search(text):
        _error('В документе допускается не более 200 000 символов без управляющих знаков.')
    return {'type':'doc', 'content':[{'type':'paragraph', 'content':[{'type':'text', 'text':line}] if line else []} for line in text.replace('\r\n', '\n').replace('\r','\n').split('\n')]}


def ensure_document_images(body, work):
    identities = document_image_ids(body)
    if not identities:
        return
    from .models import WorkImage
    images = list(WorkImage.objects.filter(pk__in=identities, work=work))
    if len(images) != len(identities) or any(not image.image or not image.image.storage.exists(image.image.name) for image in images):
        _error('Изображение документа отсутствует. Восстановите файл из резервной копии или замените изображение в черновике.')
