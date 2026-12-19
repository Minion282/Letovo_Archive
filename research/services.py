from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from accounts.models import User
from .models import Work, WorkDraft, WorkVersion, ModerationDecision, WorkEvent, Notification, WithdrawalRequest
from .access import can_edit, can_moderate, can_publish_approved, can_request_withdrawal
from .validators import validate_document
from uuid import UUID

UNCHANGED_TOPIC = object()

METADATA_FIELDS = ('title','research_year','abstract','keywords','kind','section','topic','public_author','main_file','original_name','mime_type','body','attachments','cover_image')


def selected_division(actor, data):
    from accounts.scope import accessible_divisions
    available = accessible_divisions(actor)
    division = data.get('division')
    division_id = getattr(division, 'pk', division)
    if not division_id and data.get('section'):
        division_id = data['section'].division_id
    if not division_id:
        choices = list(available[:2])
        if len(choices) != 1:
            raise ValidationError('Выберите раздел архива, в котором создаёте работу.')
        division_id = choices[0].pk
    try:
        from archive.models import Division
        division = Division.objects.select_for_update().get(pk=division_id, is_active=True, is_deleted=False)
        if not available.filter(pk=division.pk).exists():
            raise ValidationError('Выбранный раздел архива недоступен.')
        return division
    except (available.model.DoesNotExist, ValueError, TypeError):
        raise ValidationError('Выбранный раздел архива недоступен.')


def validate_classification(work, draft):
    if not getattr(work.division, 'uses_topics', True):
        if draft.topic_id:
            raise ValidationError('В этом разделе публикации добавляются напрямую в категории без тем.')
    if draft.section_id and draft.section.division_id != work.division_id:
        raise ValidationError('Категория должна принадлежать разделу архива этой работы.')
    if draft.topic_id and (not draft.section_id or draft.topic.section_id != draft.section_id):
        raise ValidationError('Тема должна принадлежать выбранной категории.')


def active_topic(metadata):
    return bool(metadata.topic_id and metadata.topic.section_id == metadata.section_id
                and metadata.topic.is_active and not metadata.topic.is_deleted)


def validate_publication_topic(work, metadata):
    if work.division.uses_topics and not active_topic(metadata):
        raise ValidationError('Перед публикацией назначьте активную тему выбранной категории.', code='publication_topic_required')


def correction_annotations(draft, incoming):
    """Keep the review immutable while allowing undo of an accepted suggestion."""
    from .document import clean_annotations
    current = clean_annotations(draft.annotations)
    incoming = clean_annotations(incoming)
    by_id = {item['id']: item for item in current}
    if set(by_id) != {item['id'] for item in incoming}:
        raise ValidationError('Список замечаний изменился. Обновите страницу или восстановите копию проверки.')
    for item in incoming:
        original = by_id[item['id']]
        # A suggestion's body edit and confirmation are one editor history
        # event. Undo can arrive after autosave; reopening that same proposal
        # only makes it pending again and blocks resubmission. Its source text
        # and source range still cannot change. clean_document checks the
        # restored working position against the incoming body, including UTF-16.
        reopening_suggestion = (original.get('kind') == 'suggestion'
                                and original['resolved'] and not item['resolved'])
        if (item['text'] != original['text']
                or item.get('kind') != original.get('kind')
                or item.get('suggestion') != original.get('suggestion')
                or (original['resolved'] and not item['resolved'] and not reopening_suggestion)
                or (original['resolved'] and not reopening_suggestion
                    and item.get('position') != original.get('position'))):
            raise ValidationError('Текст замечаний модератора сохраняется. Для возврата к проверке восстановите её копию.')
    return incoming


def current_actor(actor):
    try:
        actor = User.objects.get(pk=actor.pk, is_active=True)
    except User.DoesNotExist:
        raise PermissionDenied('Учётная запись недоступна.')
    return actor


def locked_work(pk):
    try:
        owner_id = Work.objects.values_list('owner_id', flat=True).get(pk=pk)
        owner = User.objects.select_for_update().get(pk=owner_id)
        work = Work.objects.select_for_update(of=('self',)).select_related('current_version','published_version').get(pk=pk)
    except (Work.DoesNotExist, User.DoesNotExist):
        raise Http404
    work.owner = owner
    # Taxonomy writes lock divisions before categories. Taking this same lock
    # prevents a submission from racing with section closure or deletion.
    from archive.models import Division
    work.division = Division.objects.select_for_update().get(pk=work.division_id)
    return work


def editable(work, actor):
    if not can_edit(actor, work):
        raise Http404


def _mark_current_work(work):
    # The owner's row is already locked by locked_work in both callers.
    if not work.is_current_for_student:
        Work.objects.filter(
            owner_id=work.owner_id, division_id=work.division_id, is_current_for_student=True,
        ).exclude(pk=work.pk).update(is_current_for_student=False)
        work.is_current_for_student = True


@transaction.atomic
def select_current_work(actor, pk):
    from accounts.scope import membership_for

    actor = current_actor(actor)
    if actor.role != User.Role.STUDENT:
        raise PermissionDenied
    work = locked_work(pk)
    actor = current_actor(actor)
    if work.owner_id != actor.pk or not membership_for(actor, work.division):
        raise Http404
    _mark_current_work(work)
    work.save(update_fields=['is_current_for_student'])
    return work


@transaction.atomic
def prepare_document(actor, token, division=None):
    """Reserve a private draft once, without requiring a separate user action.

    The browser keeps one random UUID for retries. The user lock serializes
    duplicate requests; an existing document is never reset by preparation.
    """
    actor = current_actor(actor)
    actor = User.objects.select_for_update().get(pk=actor.pk)
    actor = current_actor(actor)
    if actor.role not in ('STUDENT', 'CURATOR'):
        raise PermissionDenied
    try:
        identity = UUID(str(token))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError('Обновите страницу редактора: некорректный идентификатор документа.')
    from .models import DeletedWorkIdentity
    if DeletedWorkIdentity.objects.filter(pk=identity).exists():
        raise Http404
    existing = Work.objects.select_for_update().filter(pk=identity).first()
    if existing:
        requested_id = getattr(division, 'pk', division)
        if (existing.owner_id != actor.pk or existing.status != Work.Status.DRAFT
                or existing.current_version_id
                or (requested_id is not None and str(existing.division_id) != str(requested_id))):
            raise Http404
        selected_division(actor, {'division': existing.division_id})
        return existing, False
    chosen = selected_division(actor, {'division': division})
    try:
        with transaction.atomic():
            work = Work.objects.create(id=identity, owner=actor, division=chosen, draft_revision=1)
            WorkDraft.objects.create(work=work, research_year=timezone.localdate().year)
    except IntegrityError:
        # Two different accounts can deliberately supply the same UUID.
        # A collision grants neither account access to the other's document.
        raise Http404
    return work, True


def save_draft(actor, pk, data, expected_revision=0, commit_curator=False):
    saved_name = None
    storage = None
    try:
        with transaction.atomic():
            actor = current_actor(actor)
            if pk:
                work = locked_work(pk)
                actor = current_actor(actor)
                editable(work, actor)
                if work.draft_revision != expected_revision:
                    raise ValidationError('Черновик уже изменён в другой вкладке. Обновите страницу.', code='stale_revision')
                draft, created = WorkDraft.objects.select_for_update().get_or_create(work=work)
                if created and work.current_version_id:
                    for name in METADATA_FIELDS:
                        setattr(draft,name,getattr(work.current_version,name))
            else:
                if actor.role not in ('STUDENT','CURATOR'):
                    raise PermissionDenied
                User.objects.select_for_update().get(pk=actor.pk)
                actor = current_actor(actor)
                division = selected_division(actor, data)
                work = Work.objects.create(owner=actor, division=division)
                draft = WorkDraft(work=work, research_year=timezone.localdate().year)
            from .document import clean_document
            if 'metadata_comments' in data:
                from .review_fields import correction_metadata_comments
                draft.metadata_comments = correction_metadata_comments(draft.metadata_comments, data['metadata_comments'])
            if 'annotations' in data:
                draft.annotations = correction_annotations(draft, data['annotations'])
            for name in METADATA_FIELDS:
                if name not in ('main_file','original_name','mime_type','cover_image') and name in data and not (name == 'topic' and actor.role == 'STUDENT'):
                    setattr(draft, name, data[name])
            if actor.role == 'STUDENT':
                if draft.section_id and (draft.section.is_deleted or not draft.section.is_active):
                    raise ValidationError('Выберите категорию, открытую для новых работ.')
                if not work.division.uses_topics or not active_topic(draft):
                    draft.topic = None
            draft.body = clean_document(draft.body, work=work, annotations=draft.annotations,
                                        require_comment_anchors=False)
            validate_classification(work, draft)
            upload = data.get('main_file')
            if isinstance(upload, UploadedFile):
                metadata = getattr(upload, 'validated_document', None) or validate_document(upload)
                draft.original_name = metadata['original_name']
                draft.mime_type = metadata['mime_type']
                draft.main_file.save(draft.original_name, upload, save=False)
                saved_name = draft.main_file.name
                storage = draft.main_file.storage
            from .assets import validate_asset_metadata, clean_cover
            if 'cover_image' in data:draft.cover_image=clean_cover(data['cover_image'],work,actor=actor,source=draft)
            validate_asset_metadata(draft,work)
            draft.full_clean()
            draft.save()
            if commit_curator and actor.role == 'CURATOR' and work.current_version_id and work.status not in (Work.Status.DRAFT, Work.Status.CHANGES_REQUESTED):
                validate_complete(draft, allow_archived=True)
                if work.status == Work.Status.PUBLISHED:
                    validate_publication_topic(work, draft)
                snapshot = WorkVersion(work=work, number=work.current_version.number+1)
                for name in METADATA_FIELDS:
                    setattr(snapshot,name,getattr(draft,name))
                from .document import strip_comments
                snapshot.body = strip_comments(snapshot.body)
                snapshot.full_clean(); snapshot.save()
                work.current_version = snapshot
                if work.status in (Work.Status.PUBLISHED,Work.Status.WITHDRAWN) and work.published_version_id:
                    work.published_version = snapshot
                WorkEvent.objects.create(work=work,version=snapshot,actor=actor,action='CURATOR_EDITED',comment='Куратор сохранил новую редакцию работы.')
            work.draft_revision += 1
            work.save()
        return work
    except Exception:
        if saved_name and storage:
            try:
                storage.delete(saved_name)
            except OSError:
                pass
        raise


def unresolved_annotations_count(draft):
    from .document import clean_annotations
    from .review_fields import clean_metadata_comments
    return sum(not item['resolved'] for item in clean_annotations(draft.annotations or [])) + sum(not item['resolved'] for item in clean_metadata_comments(getattr(draft,'metadata_comments',[]) or []))


def validate_complete(draft, allow_archived=False, *, allow_closed_category=False):
    from .document import has_document_content, clean_document, ensure_document_images
    remaining = unresolved_annotations_count(draft)
    if remaining:
        raise ValidationError(f'Перед отправкой отметьте выполненными все замечания к фрагментам и полям работы. Осталось: {remaining}.', code='unresolved_comments')
    errors = []
    if draft.research_year is None or not 1900 <= draft.research_year <= timezone.localdate().year:
        errors.append('Укажите год работы от 1900 до текущего года.')
    if not draft.title.strip():
        errors.append('Заполните название.')
    if not draft.abstract.strip():
        errors.append('Заполните аннотацию.')
    if not draft.keywords.strip():
        errors.append('Укажите ключевые слова.')
    if not allow_archived and (not draft.work.division.is_active or draft.work.division.is_deleted):
        errors.append('Раздел архива недоступен для публикаций.')
    if not draft.section_id or (not allow_archived and (draft.section.is_deleted or (not allow_closed_category and not draft.section.is_active))):
        errors.append('Выберите активную категорию.')
    if draft.topic_id and (draft.topic.section_id != draft.section_id or (not allow_archived and not active_topic(draft))):
        errors.append('Выберите активную тему выбранной категории или уберите тему.')
    validate_classification(draft.work, draft)
    clean_document(draft.body, work=draft.work, annotations=draft.annotations)
    ensure_document_images(draft.body, draft.work)
    if draft.kind == 'MATERIAL':
        if not draft.main_file:
            errors.append('Для материала загрузите основной файл.')
    elif not has_document_content(draft.body) and not (draft.work.legacy_file_only and draft.main_file):
        errors.append('Добавьте основной текст исследования. Приложение к новой работе необязательно.')
    from .assets import validate_asset_metadata
    validate_asset_metadata(draft,draft.work)
    from .assets import validate_publication_cover
    validate_publication_cover(draft,draft.work)
    if draft.main_file and not draft.main_file.storage.exists(draft.main_file.name):
        errors.append('Загруженный файл отсутствует. Выберите его повторно.')
    if errors:
        raise ValidationError(errors)


def notify(work, event, message):
    if work.owner.role == 'STUDENT':
        Notification.objects.create(user=work.owner, work=work, event=event, message=message)


@transaction.atomic
def submit_work(actor, pk, expected_revision, confirm):
    work = locked_work(pk)
    actor = current_actor(actor)
    if work.owner_id == actor.pk and actor.role in ('STUDENT', 'CURATOR') and work.status in (Work.Status.PENDING_REVIEW, Work.Status.PUBLISHED):
        raise ValidationError('Эта версия уже отправлена. Обновите страницу работы, чтобы увидеть её текущий статус.')
    editable(work, actor)
    if not confirm:
        raise ValidationError('Подтвердите разрешение на публикацию.')
    if work.draft_revision != expected_revision:
        raise ValidationError('Версия черновика изменилась. Обновите страницу и повторите подтверждение.')
    draft = WorkDraft.objects.select_for_update(of=('self',)).select_related('section','topic','topic__section').get(work=work)
    direct = actor.role == 'CURATOR'
    if not direct and draft.topic_id and (not work.division.uses_topics or not active_topic(draft)):
        draft.topic = None
        draft.save(update_fields=['topic'])
    validate_complete(draft, allow_closed_category=direct)
    if direct:
        validate_publication_topic(work, draft)
    number = (work.current_version.number + 1) if work.current_version_id else 1
    snapshot = WorkVersion(work=work, number=number)
    for name in METADATA_FIELDS:
        setattr(snapshot, name, getattr(draft, name))
    from .document import strip_comments
    snapshot.body = strip_comments(snapshot.body)
    snapshot.full_clean()
    snapshot.save()
    work.current_version = snapshot
    work.draft_revision += 1
    if direct:
        work.status = Work.Status.PUBLISHED
        work.published_version = snapshot
        work.published_at = timezone.now()
        action = 'DIRECT_PUBLISHED'
    else:
        work.status = Work.Status.PENDING_REVIEW
        action = 'SUBMITTED'
        _mark_current_work(work)
    work.save()
    WorkEvent.objects.create(work=work, version=snapshot, actor=actor, action=action)
    return work


def reviewed_metadata_version(work, source, actor, review_title=None, review_topic=UNCHANGED_TOPIC, review_data=None):
    """Append all reviewed metadata atomically, retaining every old snapshot."""
    from django.conf import settings
    from archive.models import Section,Topic
    from .forms import normalize_keywords
    values=dict(review_data or {})
    allowed={'title','abstract','keywords','kind','research_year','section','topic','cover_image'}
    if set(values)-allowed:
        raise ValidationError('Недопустимое поле редакционной правки.')
    if review_title is not None: values['title']=review_title
    if review_topic is not UNCHANGED_TOPIC: values['topic']=review_topic
    snapshot=WorkVersion(work=work,number=source.number+1)
    for name in METADATA_FIELDS: setattr(snapshot,name,getattr(source,name))
    for name in ('title','abstract','keywords'):
        if name in values:
            if not isinstance(values[name],str):raise ValidationError('Некорректное текстовое поле.')
            setattr(snapshot,name,values[name].strip())
    if not snapshot.title or len(snapshot.title)>settings.RESEARCH_TITLE_MAX_LENGTH:
        raise ValidationError('Заполните название допустимой длины.')
    if not snapshot.abstract or len(snapshot.abstract)>settings.RESEARCH_ABSTRACT_MAX_LENGTH:
        raise ValidationError('Заполните аннотацию допустимой длины.')
    snapshot.keywords=normalize_keywords(snapshot.keywords)
    if 'kind' in values:
        if values['kind'] not in ('RESEARCH','MATERIAL'):raise ValidationError('Выберите исследование или материал.')
        snapshot.kind=values['kind']
    if 'research_year' in values:
        if type(values['research_year']) is not int:raise ValidationError('Укажите год работы.')
        snapshot.research_year=values['research_year']
    if 'section' in values:
        try: section=Section.objects.get(pk=getattr(values['section'],'pk',values['section']),division_id=work.division_id)
        except (Section.DoesNotExist,ValueError,TypeError,OverflowError):raise ValidationError('Выберите категорию этого раздела архива.')
        if section.pk!=source.section_id and section.is_deleted:raise ValidationError('Новая категория недоступна для публикаций.')
        snapshot.section=section
    if 'topic' in values:
        identity=getattr(values['topic'],'pk',values['topic'])
        if identity in (None,''):snapshot.topic=None
        else:
            try: topic=Topic.objects.select_related('section').get(pk=identity)
            except (Topic.DoesNotExist,ValueError,TypeError,OverflowError):raise ValidationError('Выберите тему выбранной категории.')
            if topic.section_id!=snapshot.section_id or topic.section.division_id!=work.division_id:raise ValidationError('Тема должна принадлежать выбранной категории этого раздела.')
            if topic.pk!=source.topic_id and (not topic.is_active or topic.is_deleted):raise ValidationError('Новая тема недоступна.')
            snapshot.topic=topic
    if not getattr(work.division,'uses_topics',True):snapshot.topic=None
    validate_classification(work,snapshot)
    if 'cover_image' in values:
        from .assets import clean_cover
        snapshot.cover_image=clean_cover(values['cover_image'],work,actor=actor,source=source)
    from .assets import validate_asset_metadata
    validate_asset_metadata(snapshot,work)
    changed=[name for name in METADATA_FIELDS if (getattr(snapshot,name).pk if name in ('section','topic','cover_image') and getattr(snapshot,name) is not None else getattr(snapshot,name)) != (getattr(source,name).pk if name in ('section','topic','cover_image') and getattr(source,name) is not None else getattr(source,name))]
    if not changed:return source
    snapshot.full_clean();snapshot.save()
    from .review_fields import FIELD_LABELS
    labels=', '.join(FIELD_LABELS.get(name,'Обложка') for name in changed)
    details=['Модератор уточнил: '+labels+'.']
    if 'title' in changed:details.append('Название: «'+source.title+'» → «'+snapshot.title+'».')
    if 'topic' in changed:details.append('Тема: «'+(source.topic.name if source.topic_id else 'Без темы')+'» → «'+(snapshot.topic.name if snapshot.topic_id else 'Без темы')+'».')
    WorkEvent.objects.create(work=work,version=snapshot,actor=actor,action='METADATA_EDITED',comment=' '.join(details))
    draft=WorkDraft.objects.select_for_update().filter(work=work).first()
    if draft:
        for name in changed:setattr(draft,name,getattr(snapshot,name))
        draft.save()
    work.draft_revision+=1
    return snapshot


def validate_approved_content(work):
    from .assets import validate_publication_cover
    from .document import ensure_document_images, has_document_content

    version = work.current_version
    if not version.section_id or version.section.is_deleted:
        raise ValidationError('Перед публикацией выберите доступную категорию.')
    if version.main_file and not version.main_file.storage.exists(version.main_file.name):
        raise ValidationError('Файл версии отсутствует. Обратитесь к оператору архива.')
    ensure_document_images(version.body, work)
    if version.kind == 'MATERIAL' and not version.main_file:
        raise ValidationError('Для материала требуется основной файл. Верните работу автору для загрузки файла.')
    if version.kind != 'MATERIAL' and not has_document_content(version.body) and not (work.legacy_file_only and version.main_file):
        raise ValidationError('Для публикации исследования требуется основной текст. Верните работу автору для заполнения.')
    validate_publication_cover(version, work)


def _set_published(work):
    work.status = Work.Status.PUBLISHED
    work.published_version = work.current_version
    work.published_at = timezone.now()


@transaction.atomic
def publish_approved_work(actor, pk, version_pk, topic):
    work = locked_work(pk)
    actor = current_actor(actor)
    if not can_publish_approved(actor, work):
        raise Http404
    if work.status != Work.Status.AWAITING_TOPIC or str(work.current_version_id) != str(version_pk):
        raise ValidationError('Состояние работы изменилось. Обновите страницу.')
    work.current_version = reviewed_metadata_version(work, work.current_version, actor, review_topic=topic)
    validate_approved_content(work)
    validate_publication_topic(work, work.current_version)
    _set_published(work)
    work.save()
    event = WorkEvent.objects.create(work=work, version=work.current_version, actor=actor, action='PUBLISHED_AFTER_TOPIC')
    notify(work, event, 'Одобренная работа опубликована.')
    return work


@transaction.atomic
def decide_work(actor, pk, version_pk, action, comment='', confirm=False, annotated_body=None, annotations=None, review_title=None, review_topic=UNCHANGED_TOPIC, review_data=None, metadata_comments=None, *, defer_publication=False):
    work = locked_work(pk)
    from accounts.models import Membership
    Membership.objects.select_for_update().filter(user=work.owner, division=work.division).first()
    try:
        actor = User.objects.select_for_update().get(pk=actor.pk, is_active=True)
    except User.DoesNotExist:
        raise Http404
    if not can_moderate(actor, work):
        raise Http404
    if work.status != Work.Status.PENDING_REVIEW or str(work.current_version_id) != str(version_pk):
        raise ValidationError('Решение уже принято или показанная версия устарела. Обновите страницу.')
    if not confirm:
        raise ValidationError('Подтвердите решение.')
    if action not in ('APPROVED', 'CHANGES_REQUESTED', 'REJECTED'):
        raise ValidationError('Выберите допустимое решение.')
    if defer_publication and action != 'APPROVED':
        raise ValidationError('Отложить публикацию можно после одобрения.')
    comment = comment.strip()
    if len(comment) > 5000:
        raise ValidationError('Замечание должно содержать не более 5000 символов.')
    if action != 'APPROVED' and not comment:
        raise ValidationError('Для возврата или отклонения требуется причина.')
    from .document import validate_review
    if action == 'CHANGES_REQUESTED':
        reviewed_body, reviewed_annotations = validate_review(annotated_body if annotated_body is not None else work.current_version.body, annotations or [], work.current_version.body, work)
    else:
        if annotations:
            raise ValidationError('Замечания и предложенные правки доступны при возврате на доработку.')
        reviewed_body, reviewed_annotations = {}, []
    source = work.current_version
    from .review_fields import clean_new_metadata_comments
    reviewed_metadata_comments = clean_new_metadata_comments(metadata_comments or [],source)
    if action != 'CHANGES_REQUESTED' and reviewed_metadata_comments:
        raise ValidationError('Замечания к полям доступны при возврате на доработку.')
    work.current_version = reviewed_metadata_version(work, source, actor, review_title, review_topic, review_data)
    if action == 'APPROVED':
        if not defer_publication:
            validate_publication_topic(work, work.current_version)
        elif not work.division.uses_topics or active_topic(work.current_version):
            raise ValidationError('Тема уже назначена или не требуется. Нажмите «Опубликовать».')
        validate_approved_content(work)
    recorded_action = ModerationDecision.Action.APPROVED_PENDING_TOPIC if defer_publication else action
    ModerationDecision.objects.create(version=work.current_version, moderator=actor, action=recorded_action, comment=comment, annotated_body=reviewed_body, annotations=reviewed_annotations, metadata_comments=reviewed_metadata_comments)
    event = WorkEvent.objects.create(work=work, version=work.current_version, actor=actor, action=recorded_action, comment=comment)
    if defer_publication:
        work.status = Work.Status.AWAITING_TOPIC
        message = 'Работа одобрена. Она будет опубликована после назначения темы.'
    elif action == 'APPROVED':
        _set_published(work)
        message = 'Ваше исследование одобрено и опубликовано.'
    elif action == 'CHANGES_REQUESTED':
        work.status = Work.Status.CHANGES_REQUESTED
        draft, _ = WorkDraft.objects.get_or_create(work=work)
        for name in METADATA_FIELDS:
            setattr(draft, name, getattr(work.current_version, name))
        draft.body = reviewed_body
        draft.annotations = reviewed_annotations
        draft.metadata_comments = reviewed_metadata_comments
        draft.save()
        work.draft_revision += 1
        message = 'Исследование возвращено на доработку. Прочитайте замечания модератора.'
    else:
        work.status = Work.Status.REJECTED
        message = 'Исследование отклонено. Прочитайте причину решения.'
    work.save()
    notify(work, event, message)
    return work


def _withdraw_publication(work, actor, reason):
    work.status = Work.Status.WITHDRAWN
    work.save(update_fields=['status', 'updated_at'])
    event = WorkEvent.objects.create(work=work, version=work.published_version, actor=actor, action='WITHDRAWN', comment=reason)
    work.withdrawal_requests.filter(status=WithdrawalRequest.Status.PENDING).update(status=WithdrawalRequest.Status.APPROVED)
    notify(work, event, 'Ваша работа снята с публикации куратором. Причина доступна в истории.')
    return work


@transaction.atomic
def request_withdrawal(actor, pk, reason=''):
    work = locked_work(pk)
    actor = current_actor(actor)
    if not can_request_withdrawal(actor, work):
        raise Http404
    _, created = work.withdrawal_requests.get_or_create(
        status=WithdrawalRequest.Status.PENDING, defaults={'reason': reason.strip()},
    )
    return created


@transaction.atomic
def decide_withdrawal_request(actor, pk, request_pk, action):
    work = locked_work(pk)
    actor = current_actor(actor)
    if actor.role != 'CURATOR':
        raise Http404
    try:
        application = work.withdrawal_requests.get(pk=request_pk)
    except WithdrawalRequest.DoesNotExist:
        raise Http404
    if application.status != WithdrawalRequest.Status.PENDING or work.status != Work.Status.PUBLISHED:
        raise ValidationError('Этот запрос уже рассмотрен или работа больше не опубликована.')
    if action == 'approve':
        _withdraw_publication(work, actor, 'По запросу автора.')
    elif action == 'deny':
        application.status = WithdrawalRequest.Status.DENIED
        application.save(update_fields=['status'])
        event = WorkEvent.objects.create(work=work, version=work.published_version, actor=actor, action='WITHDRAWAL_DENIED')
        notify(work, event, 'Куратор отклонил запрос на снятие работы с публикации. Работа остаётся в архиве.')
    else:
        raise ValidationError('Выберите решение по запросу.')


@transaction.atomic
def change_visibility(actor, pk, expected_status, action, reason='', confirm=False):
    work = locked_work(pk)
    actor = current_actor(actor)
    if actor.role != 'CURATOR':
        raise Http404
    if not confirm:
        raise ValidationError('Подтвердите действие.')
    if work.status != expected_status:
        raise ValidationError('Состояние публикации изменилось. Обновите страницу.')
    reason = reason.strip()
    if action == 'withdraw' and work.status == Work.Status.PUBLISHED:
        if not reason:
            raise ValidationError('Укажите причину снятия с публикации.')
        return _withdraw_publication(work, actor, reason)
    elif action == 'restore' and work.status == Work.Status.WITHDRAWN:
        if not work.published_version_id or (work.published_version.main_file and not work.published_version.main_file.storage.exists(work.published_version.main_file.name)):
            raise ValidationError('Исходный файл отсутствует. Восстановите файл из резервной копии.')
        if not work.division.is_active or work.division.is_deleted:
            raise ValidationError('Сначала восстановите доступность раздела архива.')
        validate_publication_topic(work, work.published_version)
        from .document import ensure_document_images
        ensure_document_images(work.published_version.body, work)
        from .assets import validate_publication_cover
        validate_publication_cover(work.published_version,work)
        work.status = Work.Status.PUBLISHED
        event_action = 'RESTORED'
        message = 'Публикация вашей работы восстановлена.'
    else:
        raise ValidationError('Это действие недоступно для текущего состояния работы.')
    work.save(update_fields=['status','updated_at'])
    event = WorkEvent.objects.create(work=work, version=work.published_version, actor=actor, action=event_action, comment=reason)
    notify(work, event, message)
    return work


@transaction.atomic
def recall_submission(actor, pk, expected_version, confirm):
    work = locked_work(pk)
    actor = current_actor(actor)
    if actor.role != 'STUDENT' or actor.pk != work.owner_id:
        raise Http404
    from accounts.scope import membership_for
    if membership_for(actor, work.division) is None:
        raise Http404
    if not confirm:
        raise ValidationError('Подтвердите отзыв работы в черновик.')
    if str(work.current_version_id) != str(expected_version):
        raise ValidationError('Показанная версия устарела. Обновите страницу работы.')
    if work.status != Work.Status.PENDING_REVIEW:
        if work.status == Work.Status.DRAFT and WorkEvent.objects.filter(work=work, version_id=expected_version, action='SUBMISSION_RECALLED').exists():
            raise ValidationError('Работа уже отозвана в черновик. Можно продолжить редактирование.')
        raise ValidationError('Отзыв недоступен: работа уже рассмотрена или её состояние изменилось. Обновите страницу.')
    return_submission_to_draft(work, actor, action='SUBMISSION_RECALLED')
    return work


def return_submission_to_draft(work, actor, *, action):
    draft, created = WorkDraft.objects.get_or_create(work=work)
    if created and work.current_version_id:
        for name in METADATA_FIELDS:
            setattr(draft, name, getattr(work.current_version, name))
        draft.save()
    work.status = Work.Status.DRAFT
    work.draft_revision += 1
    work.save(update_fields=['status', 'draft_revision', 'updated_at'])
    return WorkEvent.objects.create(work=work, version=work.current_version, actor=actor, action=action)


@transaction.atomic
def restore_reviewed_document(actor, pk, version_pk, expected_revision, confirm=True):
    work = locked_work(pk)
    actor = current_actor(actor)
    editable(work, actor)
    if not confirm:
        raise ValidationError('Подтвердите восстановление текста и замечаний из копии проверки.')
    if work.draft_revision != expected_revision:
        raise ValidationError('Черновик уже изменён. Обновите страницу перед восстановлением.')
    try:
        decision = ModerationDecision.objects.select_related('version').get(
            version_id=version_pk, version__work=work, action='CHANGES_REQUESTED',
        )
    except (ModerationDecision.DoesNotExist, ValueError):
        raise Http404
    draft = WorkDraft.objects.select_for_update().get(work=work)
    from .document import clean_document, clean_annotations
    draft.annotations = clean_annotations(decision.annotations)
    draft.body = clean_document(decision.annotated_body, work=work, annotations=draft.annotations)
    from .review_fields import clean_metadata_comments
    draft.metadata_comments=clean_metadata_comments(decision.metadata_comments or [],decision.version)
    draft.save(update_fields=['body', 'annotations', 'metadata_comments', 'updated_at'])
    work.draft_revision += 1
    work.save(update_fields=['draft_revision', 'updated_at'])
    WorkEvent.objects.create(work=work, version=decision.version, actor=actor, action='REVIEW_RESTORED')
    return work
