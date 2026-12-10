from django import template
from research.suggestions import annotation_quote

register = template.Library()


@register.simple_tag
def proposal_quote(body, annotation):
    return annotation_quote(body, annotation)
