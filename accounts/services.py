from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone
from .models import AssignmentEvent, Membership, User


def require_curator(user):
    if not user.is_authenticated or not user.is_active or user.role != User.Role.CURATOR:
        raise PermissionDenied


def _locked_membership(user, division_id=None):
    queryset = Membership.objects.select_for_update(of=('self',)).select_related('division').filter(user=user, division__is_active=True, division__is_deleted=False)
    if division_id is not None:
        membership = queryset.filter(division_id=division_id).first()
    else:
        choices = list(queryset[:2])
        membership = choices[0] if len(choices) == 1 else None
    if not membership:
        raise ValidationError('Выберите доступный раздел, в котором состоит пользователь.')
    return membership


@transaction.atomic
def assign_moderator(actor, student_id, moderator_id, division_id=None):
    require_curator(actor)
    student = User.objects.select_for_update().get(pk=student_id, role=User.Role.STUDENT)
    membership = _locked_membership(student, division_id)
    moderator = User.objects.select_for_update().get(pk=moderator_id)
    moderator_membership = Membership.objects.select_for_update().filter(user=moderator, division_id=membership.division_id, moderator_status=User.ModeratorStatus.APPROVED).first()
    if not moderator.is_active or moderator.role != User.Role.MODERATOR or not moderator_membership:
        raise ValidationError('Выберите активного модератора, одобренного в этом разделе.')
    if membership.assigned_moderator_id == moderator.id:
        raise ValidationError('Этот модератор уже назначен ученику в данном разделе.')
    previous_id = membership.assigned_moderator_id
    membership.assigned_moderator = moderator
    membership.save(update_fields=['assigned_moderator'])
    AssignmentEvent.objects.create(student=student, division=membership.division, previous_moderator_id=previous_id, moderator=moderator, actor=actor)
    return membership


@transaction.atomic
def decide_application(actor, applicant_id, decision, comment='', division_id=None):
    require_curator(actor)
    try:
        applicant = User.objects.select_for_update().get(pk=applicant_id, role=User.Role.MODERATOR)
    except User.DoesNotExist:
        raise ValidationError('Заявка уже удалена. Обновите список пользователей.')
    membership = _locked_membership(applicant, division_id)
    if decision not in [User.ModeratorStatus.APPROVED, User.ModeratorStatus.REJECTED]:
        raise ValidationError('Некорректное решение.')
    if membership.moderator_status != User.ModeratorStatus.PENDING:
        raise ValidationError('По заявке в этом разделе уже принято решение. Обновите страницу.')
    membership.moderator_status = decision
    membership.application_comment = comment.strip()
    membership.application_decided_by = actor
    membership.application_decided_at = timezone.now()
    membership.save(update_fields=['moderator_status', 'application_comment', 'application_decided_by', 'application_decided_at'])
    membership.account_deleted = False
    membership.account_deactivated = False
    if decision == User.ModeratorStatus.REJECTED and not Membership.objects.filter(user=applicant, moderator_status=User.ModeratorStatus.APPROVED).exists():
        # A new, unapproved account has no retained archive obligations. Remove
        # its memberships in the same savepoint: PROTECT references must never
        # cause a partly deleted account or destroy assignments/history.
        try:
            with transaction.atomic():
                Membership.objects.filter(user=applicant).delete()
                applicant.delete()
        except ProtectedError:
            applicant.is_active = False
            applicant.save(update_fields=['is_active'])
            membership.account_deactivated = True
            membership.application_comment = (membership.application_comment + '\n\n' if membership.application_comment else '') + 'Учётная запись отключена. Удаление невозможно: с ней связаны сохранённые работы, решения или назначения.'
            membership.save(update_fields=['application_comment'])
        else:
            membership.account_deleted = True
    return membership


@transaction.atomic
def toggle_user_active(actor, user_id, expected_active=None):
    require_curator(actor)
    target = User.objects.select_for_update().get(pk=user_id)
    if target.role == User.Role.CURATOR:
        raise ValidationError('Исходного куратора нельзя деактивировать.')
    if expected_active is not None and target.is_active != expected_active:
        raise ValidationError('Состояние учётной записи уже изменилось. Откройте подтверждение заново.')
    if target.is_active and target.role == User.Role.MODERATOR:
        students = [f'{membership.user.full_name} ({membership.division.name})' for membership in Membership.objects.filter(assigned_moderator=target, user__role=User.Role.STUDENT, division__is_deleted=False).select_related('user', 'division')]
        if students:
            raise ValidationError('Сначала переназначьте учеников: ' + ', '.join(students))
    target.is_active = not target.is_active
    target.save(update_fields=['is_active'])
    return target


@transaction.atomic
def update_profile(actor, *, full_name, email, school_class=None, current_password=''):
    """Update only self-service fields after locking the current account."""
    try:
        user = User.objects.select_for_update().get(pk=actor.pk, is_active=True)
    except User.DoesNotExist:
        raise PermissionDenied('Учётная запись недоступна.')
    email = email.strip().lower()
    if email != user.email and not user.check_password(current_password):
        raise ValidationError({'current_password': 'Для изменения почты введите верный текущий пароль.'})
    if User.objects.filter(email__iexact=email).exclude(pk=user.pk).exists():
        raise ValidationError({'email': 'Этот адрес уже используется. Укажите другой.'})
    user.full_name = full_name.strip()
    user.email = email
    fields = ['full_name', 'email']
    if user.role == User.Role.STUDENT:
        user.school_class = (school_class or '').strip()
        if not user.school_class:
            raise ValidationError({'school_class': 'Укажите класс или год обучения.'})
        fields.append('school_class')
    user.save(update_fields=fields)
    return user



def find_registration_division(code, *, lock=False):
    from archive.models import ArchiveSettings, Division
    configs = ArchiveSettings.objects
    divisions = Division.objects.filter(is_active=True, is_deleted=False, registration_open=True).order_by('pk')
    if lock:
        configs = configs.select_for_update()
        divisions = divisions.select_for_update()
    config = configs.filter(pk=1, registration_open=True).first()
    if not config:
        raise ValidationError('Код раздела недействителен или регистрация приостановлена.')
    matches = [division for division in divisions if division.check_registration_code(code)]
    if len(matches) != 1:
        raise ValidationError('Код раздела недействителен или регистрация приостановлена.')
    return matches[0]


@transaction.atomic
def join_division(actor, code, *, planned_section=None, planned_topic=None):
    try:
        user = User.objects.select_for_update().get(pk=actor.pk, is_active=True)
    except User.DoesNotExist:
        raise PermissionDenied
    if user.role not in (User.Role.STUDENT, User.Role.MODERATOR):
        raise PermissionDenied('Присоединяться к разделам могут ученики и модераторы.')
    division = find_registration_division(code, lock=True)
    if Membership.objects.filter(user=user, division=division).exists():
        raise ValidationError('Вы уже состоите в этом разделе.')
    section, topic = validate_publication_plan(division, planned_section, planned_topic, required=user.role == User.Role.STUDENT, lock=True)
    return Membership.objects.create(user=user, division=division, planned_section=section, planned_topic=topic)


@transaction.atomic
def connect_archive(actor, role, code, *, school_class='', planned_section=None, planned_topic=None):
    """Enroll a reader once without replacing their account or their likes."""
    if role not in (User.Role.STUDENT, User.Role.MODERATOR):
        raise PermissionDenied
    try:
        user = User.objects.select_for_update().get(pk=actor.pk, is_active=True, role=User.Role.READER)
    except User.DoesNotExist:
        raise PermissionDenied('Подключение доступно только читателю.')
    division = find_registration_division(code, lock=True)
    if Membership.objects.filter(user=user).exists():
        raise ValidationError('Подключение уже выполнено. Обновите страницу.')
    section, topic = validate_publication_plan(division, planned_section, planned_topic, required=role == User.Role.STUDENT, lock=True)
    if role == User.Role.STUDENT and (not isinstance(school_class, str) or not school_class.strip() or len(school_class.strip()) > 40):
        raise ValidationError({'school_class': 'Укажите класс или год обучения.'})
    membership = Membership.objects.create(user=user, division=division, planned_section=section, planned_topic=topic)
    user.role = role
    user.school_class = school_class.strip() if role == User.Role.STUDENT else ''
    user.moderator_status = User.ModeratorStatus.PENDING
    user.save(update_fields=['role', 'school_class', 'moderator_status'])
    return user, membership


def validate_publication_plan(division, section=None, topic=None, *, required=True, lock=False):
    """Revalidate a registration plan inside the enrollment transaction."""
    from archive.models import Section, Topic
    sections = Section.objects.filter(division=division, is_active=True, is_deleted=False)
    if lock:
        sections = sections.select_for_update(of=('self',))
    selected = None
    if section not in (None, ''):
        try:
            selected = sections.get(pk=getattr(section, 'pk', section))
        except (Section.DoesNotExist, ValueError, TypeError, OverflowError):
            raise ValidationError({'planned_section': 'Выберите открытую категорию этого раздела.'})
    else:
        options = list(sections[:2])
        if len(options) == 1:
            selected = options[0]
        elif required and options:
            raise ValidationError({'planned_section': 'Выберите категорию, в которой планируете публиковать работу.'})
    if not getattr(division, 'uses_topics', True):
        return selected, None
    selected_topic = None
    if topic not in (None, ''):
        try:
            topics = Topic.objects.select_for_update(of=('self',)) if lock else Topic.objects
            selected_topic = topics.get(pk=getattr(topic, 'pk', topic), section=selected, is_active=True, is_deleted=False, section__is_active=True, section__is_deleted=False, section__division=division)
        except (Topic.DoesNotExist, ValueError, TypeError, OverflowError):
            raise ValidationError({'planned_topic': 'Выберите открытую тему выбранной категории.'})
    elif required and selected and Topic.objects.filter(section=selected, is_active=True, is_deleted=False).exists():
        raise ValidationError({'planned_topic': 'Выберите планируемую тему.'})
    return selected, selected_topic
