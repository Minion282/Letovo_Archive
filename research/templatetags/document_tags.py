from django import template
from django.core.exceptions import ValidationError
from django.utils.html import format_html
from research.document import render_document

register = template.Library()


@register.simple_tag
def rich_document(body, work, annotations=None):
    try:
        return render_document(body, work=work, annotations=annotations)
    except ValidationError:
        return format_html('<p class="notice">{}</p>', 'Текст документа недоступен. Обратитесь к оператору архива.')
