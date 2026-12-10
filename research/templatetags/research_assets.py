from django import template
from research.assets import asset_context, cover_url

register = template.Library()


@register.simple_tag(takes_context=True)
def work_cover_url(context, work, metadata=None):
    if metadata is None:
        metadata = work.current_version if work.current_version_id else getattr(work, 'draft', None)
    return cover_url(work, metadata, getattr(context.get('request'), 'user', None)) if metadata else ''


@register.simple_tag(takes_context=True)
def work_assets(context, work, metadata):
    return asset_context(work, metadata, getattr(context.get('request'), 'user', None))['assets']


@register.simple_tag(takes_context=True)
def asset_editor_state(context, work, form):
    """Retain valid staged references when another form field has an error."""
    import json
    from types import SimpleNamespace
    from django.core.exceptions import ValidationError
    from research.assets import clean_attachment_ids, clean_cover
    request = context.get('request')
    user = getattr(request, 'user', None)
    metadata = getattr(form, 'instance', None) or (work.current_version if work else None)
    if not work:
        return asset_context(work, metadata, user, editing=True)
    attachments = getattr(metadata, 'attachments', []) or []
    cover = getattr(metadata, 'cover_image', None)
    if 'attachments' in form.fields:
        incoming = form['attachments'].value()
        try:
            if isinstance(incoming, str): incoming = json.loads(incoming)
            attachments = clean_attachment_ids(incoming, work)
        except (ValueError, TypeError, ValidationError):
            pass
    cover_field = 'review_cover_image' if 'review_cover_image' in form.fields else 'cover_image'
    if cover_field in form.fields:
        try:
            cover = clean_cover(form[cover_field].value(), work, actor=user, source=metadata)
        except ValidationError:
            pass
    staged = SimpleNamespace(attachments=attachments, cover_image_id=cover.pk if cover else None)
    return asset_context(work, staged, user, editing=True)
