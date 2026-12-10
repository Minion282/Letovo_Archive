"""Show reviewers' metadata edits by comparing retained immutable snapshots."""
from .review_fields import FIELD_LABELS

REPORT_FIELDS = ('title', 'abstract', 'kind', 'research_year', 'section', 'topic', 'keywords')
KIND_LABELS = {'RESEARCH': 'Исследование', 'MATERIAL': 'Материал', 'PROJECT': 'Проект'}


def value(version, field):
    if field in ('section', 'topic'):
        return getattr(version, field + '_id')
    return getattr(version, field)


def display(version, field):
    raw = getattr(version, field)
    if field in ('section', 'topic'):
        return raw.name if raw else ('Без темы' if field == 'topic' else 'Не указана')
    if field == 'kind':
        return KIND_LABELS.get(raw, raw)
    return str(raw) if raw not in (None, '') else 'Не указано'


def attach_review_changes(versions, events):
    """Require a real review edit event and decision; never infer author edits."""
    by_number = {version.number: version for version in versions}
    edits = {event.version_id: event for event in events if event.action == 'METADATA_EDITED'}
    reports = []
    for version in versions:
        version.review_changes = None
        source = by_number.get(version.number - 1)
        event = edits.get(version.pk)
        if not source or source.work_id != version.work_id or not event or not hasattr(version, 'decision'):
            continue
        if event.work_id != version.work_id or event.actor_id != version.decision.moderator_id:
            continue
        rows = [{'field': field, 'label': FIELD_LABELS[field], 'before': display(source, field), 'after': display(version, field)}
                for field in REPORT_FIELDS if value(source, field) != value(version, field)]
        if not rows:
            continue
        report = {'source_number': source.number, 'version_number': version.number,
                  'actor': event.actor, 'created_at': event.created_at, 'rows': rows}
        version.review_changes = report
        reports.append(report)
    return reports
