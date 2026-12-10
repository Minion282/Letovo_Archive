"""Explicit conversion of V1 test fixtures to the V1.2 membership schema.

Only tests import this module. Production authorization never reads the old
global moderator assignment or application status.
"""
import json

DOCUMENT_BODY = json.dumps({'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Основной текст вымышленного исследования.'}]}]}, ensure_ascii=False)


def division_fixture():
    from accounts.models import User, Membership
    from archive.models import ArchiveSettings, Bootstrap, Division
    Bootstrap.objects.get_or_create(pk=1)
    config = ArchiveSettings.objects.get(pk=1)
    division = Division.objects.filter(is_deleted=False).first()
    if division is None:
        division = Division.objects.create(
            name='Основной раздел', description='Исследования для проверки рабочих процессов.',
            registration_code_hash=config.registration_code_hash,
        )
    for user in User.objects.exclude(role='CURATOR'):
        Membership.objects.get_or_create(user=user, division=division, defaults={
            'moderator_status': user.moderator_status,
            'assigned_moderator_id': user.assigned_moderator_id,
        })
    return division
