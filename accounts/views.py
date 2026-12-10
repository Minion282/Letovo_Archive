from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView, PasswordChangeView
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods, require_safe
from .forms import ApplicationDecisionForm, AssignmentForm, ChooseDivisionForm, ConnectArchiveForm, CuratorRegistrationForm, JoinDivisionForm, LoginForm, ProfileForm, ReaderRegistrationForm, RegistrationForm
from .models import Membership, User
from .services import assign_moderator, connect_archive, decide_application, find_registration_division, join_division as join_division_service, require_curator, toggle_user_active, update_profile, validate_publication_plan
from .scope import accessible_divisions, get_active_division, membership_for


class AccountLoginView(LoginView):
    template_name = 'accounts/login.html'
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def get_success_url(self):
        self.request.session.pop('active_division_id', None)
        if self.request.user.role == User.Role.READER:
            return self.get_redirect_url() or reverse_lazy('archive:home')
        if self.request.user.role in (User.Role.STUDENT, User.Role.MODERATOR) and accessible_divisions(self.request.user).count() > 1:
            return reverse_lazy('accounts:choose_division')
        get_active_division(self.request)
        return super().get_success_url()


class AccountLogoutView(LogoutView):
    next_page = '/'


class AccountPasswordChangeView(PasswordChangeView):
    template_name = 'accounts/password_change.html'
    success_url = reverse_lazy('accounts:dashboard')

    def get_success_url(self):
        if self.request.user.role == User.Role.READER:
            return reverse_lazy('accounts:profile')
        return super().get_success_url()

    def form_valid(self, form):
        messages.success(self.request, 'Пароль изменён.')
        return super().form_valid(form)


def _open_bootstrap():
    from archive.models import Bootstrap
    bootstrap = Bootstrap.objects.filter(pk=1).first()
    if not bootstrap or bootstrap.closed_at or bootstrap.curator_id or User.objects.filter(role=User.Role.CURATOR).exists():
        raise Http404
    return bootstrap


@sensitive_post_parameters('password1', 'password2', 'setup_token')
@require_http_methods(['GET', 'POST'])
def curator_register(request):
    from archive.models import Bootstrap
    _open_bootstrap()
    if not settings.SETUP_TOKEN:
        return render(request, 'accounts/setup_unavailable.html', status=503)
    form = CuratorRegistrationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                bootstrap = Bootstrap.objects.select_for_update().get(pk=1)
                if bootstrap.closed_at or bootstrap.curator_id or User.objects.filter(role=User.Role.CURATOR).exists():
                    raise Http404
                curator = form.save()
                bootstrap.curator = curator
                bootstrap.closed_at = timezone.now()
                bootstrap.save(update_fields=['curator', 'closed_at'])
        except IntegrityError:
            _open_bootstrap()
            form.add_error(None, 'Не удалось завершить регистрацию. Проверьте данные и повторите попытку.')
        else:
            login(request, curator)
            messages.success(request, 'Куратор зарегистрирован. Регистрация кураторов окончательно закрыта. Настройте архив.')
            return redirect('archive:settings')
    return render(request, 'accounts/register.html', {'form': form, 'heading': 'Создать архив', 'is_curator': True})


def _registration_config():
    from archive.models import ArchiveSettings
    config = ArchiveSettings.objects.filter(pk=1).first()
    if not config or not config.registration_open:
        raise Http404
    return config


@require_safe
def register_choice(request):
    _registration_config()
    return render(request, 'accounts/register_choice.html', {'next': _registration_next(request)})


def _registration_next(request):
    target = request.POST.get('next') or request.GET.get('next', '')
    if url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return target
    return ''


@never_cache
@sensitive_post_parameters('password1', 'password2', 'archive_code')
@require_http_methods(['GET', 'POST'])
def register(request, role):
    _registration_config()
    if role == 'reader':
        return _register_reader(request)
    roles = {'student': User.Role.STUDENT, 'moderator': User.Role.MODERATOR}
    if role not in roles:
        raise Http404
    preparing = request.method == 'POST' and request.POST.get('intent') == 'refresh_plan'
    planning_error = ''
    division = None
    if preparing:
        try:
            division = find_registration_division(request.POST.get('archive_code', '')[:200])
        except ValidationError as error:
            planning_error = ' '.join(error.messages)
        initial = {name: request.POST.get(name, '') for name in ('archive_code', 'full_name', 'email', 'school_class', 'planned_section', 'planned_topic')}
        form = RegistrationForm(initial=initial, role=roles[role], division=division)
    else:
        form = RegistrationForm(request.POST or None, role=roles[role])
    if request.method == 'POST' and not preparing and form.is_valid():
        try:
            with transaction.atomic():
                division = find_registration_division(form.cleaned_data['archive_code'], lock=True)
                section, topic = validate_publication_plan(division, form.cleaned_data.get('planned_section'), form.cleaned_data.get('planned_topic'), required=roles[role] == User.Role.STUDENT, lock=True)
                user = form.save()
                Membership.objects.create(user=user, division=division, planned_section=section, planned_topic=topic)
        except ValidationError as error:
            _plan_form_error(form, error)
        except IntegrityError:
            form.add_error('email', 'Учётная запись с такой электронной почтой уже существует.')
        else:
            login(request, user)
            request.session['active_division_id'] = division.pk
            messages.success(request, 'Учётная запись создана.' if role == 'student' else 'Заявка на права модератора в выбранном разделе отправлена куратору.')
            return redirect('accounts:dashboard')
    return render(request, 'accounts/register.html', {'form': form, 'heading': 'Регистрация ученика' if role == 'student' else 'Заявка модератора', 'planning_error': planning_error, 'is_student': roles[role] == User.Role.STUDENT})


def _register_reader(request):
    form = ReaderRegistrationForm(request.POST or None)
    target = _registration_next(request)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
        except IntegrityError:
            form.add_error('email', 'Учётная запись с такой электронной почтой уже существует.')
        else:
            login(request, user)
            request.session.pop('active_division_id', None)
            messages.success(request, 'Аккаунт читателя создан. Теперь вы можете ставить лайки работам.')
            return redirect(target or 'archive:home')
    return render(request, 'accounts/register.html', {'form': form, 'heading': 'Регистрация читателя', 'is_reader': True, 'next': target})


@login_required
@never_cache
@require_safe
def connect_choice(request):
    if request.user.role != User.Role.READER:
        raise PermissionDenied
    _registration_config()
    return render(request, 'accounts/connect_choice.html')


@login_required
@never_cache
@sensitive_post_parameters('archive_code')
@require_http_methods(['GET', 'POST'])
def connect(request, role):
    if request.user.role != User.Role.READER:
        raise PermissionDenied
    _registration_config()
    roles = {'student': User.Role.STUDENT, 'moderator': User.Role.MODERATOR}
    if role not in roles:
        raise Http404
    selected_role = roles[role]
    preparing = request.method == 'POST' and request.POST.get('intent') == 'refresh_plan'
    planning_error = ''
    division = None
    if preparing:
        try:
            division = find_registration_division(request.POST.get('archive_code', '')[:200])
        except ValidationError as error:
            planning_error = ' '.join(error.messages)
        form = ConnectArchiveForm(initial={name: request.POST.get(name, '') for name in ('archive_code', 'planned_section', 'planned_topic', 'school_class')}, role=selected_role, division=division)
    else:
        form = ConnectArchiveForm(request.POST or None, role=selected_role)
    if request.method == 'POST' and not preparing and form.is_valid():
        try:
            user, membership = connect_archive(request.user, selected_role, form.cleaned_data['archive_code'], school_class=form.cleaned_data.get('school_class', ''), planned_section=form.cleaned_data.get('planned_section'), planned_topic=form.cleaned_data.get('planned_topic'))
        except ValidationError as error:
            _plan_form_error(form, error)
        except IntegrityError:
            form.add_error(None, 'Подключение уже выполнено. Обновите страницу.')
        else:
            request.user = user
            request.session['active_division_id'] = membership.division_id
            messages.success(request, 'Вы подключились к разделу как ученик.' if selected_role == User.Role.STUDENT else 'Заявка модератора отправлена куратору. Лайки доступны, пока заявка рассматривается.')
            return redirect('accounts:dashboard')
    return render(request, 'accounts/connect.html', {'form': form, 'is_student': selected_role == User.Role.STUDENT, 'planning_error': planning_error})


@login_required
@require_safe
def dashboard(request):
    from archive.models import ArchiveSettings
    if request.user.role == User.Role.READER:
        return redirect('archive:home')
    if request.user.role == User.Role.CURATOR:
        if not ArchiveSettings.objects.filter(pk=1).exists():
            return redirect('archive:settings')
        return redirect('research:index')
    division = get_active_division(request)
    if not division:
        return redirect('accounts:choose_division')
    membership = membership_for(request.user, division)
    if request.user.role == User.Role.MODERATOR and (not membership or membership.moderator_status != User.ModeratorStatus.APPROVED):
        return render(request, 'accounts/application_status.html', {'membership': membership, 'active_division': division, 'available_division_count': accessible_divisions(request.user).count()})
    return redirect('research:index')


@login_required
@require_safe
def users(request):
    require_curator(request.user)
    queryset = User.objects.prefetch_related('memberships__division', 'memberships__assigned_moderator', 'memberships__planned_section', 'memberships__planned_topic')
    query = request.GET.get('q', '').strip()[:120]
    valid_views = ('all', 'students', 'moderators', 'readers', 'pending', 'unassigned', 'inactive')
    selected_view = request.GET.get('view', '')
    uses_legacy_filters = selected_view not in valid_views
    legacy_status = ''
    legacy_role = ''
    if uses_legacy_filters:
        legacy_status = request.GET.get('status', '')
        legacy_role = request.GET.get('role', '')
        if legacy_status in ('pending', 'unassigned', 'inactive'):
            selected_view = legacy_status
        else:
            selected_view = {'STUDENT': 'students', 'MODERATOR': 'moderators', 'READER': 'readers'}.get(legacy_role, 'all')
    if query:
        queryset = queryset.filter(Q(full_name__icontains=query) | Q(email__icontains=query) | Q(school_class__icontains=query))
    if uses_legacy_filters:
        if legacy_role in User.Role.values:
            queryset = queryset.filter(role=legacy_role)
        if legacy_status == 'pending':
            queryset = queryset.filter(role=User.Role.MODERATOR, memberships__moderator_status=User.ModeratorStatus.PENDING, memberships__division__is_deleted=False, memberships__division__is_active=True)
        elif legacy_status == 'unassigned':
            queryset = queryset.filter(role=User.Role.STUDENT, memberships__assigned_moderator__isnull=True, memberships__division__is_deleted=False, memberships__division__is_active=True)
        elif legacy_status == 'inactive':
            queryset = queryset.filter(is_active=False)
    elif selected_view == 'students':
        queryset = queryset.filter(role=User.Role.STUDENT)
    elif selected_view == 'moderators':
        queryset = queryset.filter(role=User.Role.MODERATOR)
    elif selected_view == 'readers':
        queryset = queryset.filter(role=User.Role.READER)
    elif selected_view == 'pending':
        queryset = queryset.filter(role=User.Role.MODERATOR, memberships__moderator_status=User.ModeratorStatus.PENDING, memberships__division__is_deleted=False, memberships__division__is_active=True)
    elif selected_view == 'unassigned':
        queryset = queryset.filter(role=User.Role.STUDENT, memberships__assigned_moderator__isnull=True, memberships__division__is_deleted=False, memberships__division__is_active=True)
    elif selected_view == 'inactive':
        queryset = queryset.filter(is_active=False)
    page = Paginator(queryset.distinct(), 20).get_page(request.GET.get('page'))
    from urllib.parse import urlencode
    view_labels = [('all', 'Все'), ('students', 'Ученики'), ('moderators', 'Модераторы'), ('readers', 'Читатели'), ('pending', 'Заявки'), ('unassigned', 'Без модератора'), ('inactive', 'Неактивные')]
    views = [{'value': value, 'label': label, 'query': urlencode({'view': value, 'q': query})} for value, label in view_labels]
    pagination_params = {'q': query, 'role': legacy_role, 'status': legacy_status} if uses_legacy_filters else {'view': selected_view, 'q': query}
    return render(request, 'accounts/users.html', {
        'page_obj': page, 'query': query, 'selected_view': selected_view, 'user_views': views,
        'pending_count': Membership.objects.filter(user__role=User.Role.MODERATOR, moderator_status=User.ModeratorStatus.PENDING, division__is_deleted=False, division__is_active=True).count(),
        'query_string': urlencode(pagination_params),
    })


@login_required
@require_safe
def user_detail(request, pk):
    require_curator(request.user)
    target = get_object_or_404(User, pk=pk)
    memberships = list(target.memberships.select_related('division', 'assigned_moderator', 'application_decided_by', 'planned_section', 'planned_topic'))
    for membership in memberships:
        membership.assignment_form = AssignmentForm(auto_id=f'id_assignment_{membership.pk}_%s', division=membership.division, initial={'division_id': membership.division_id, 'moderator': membership.assigned_moderator_id})
        membership.application_form = ApplicationDecisionForm(auto_id=f'id_application_{membership.pk}_%s', initial={'division_id': membership.division_id})
        membership.assignment_history = list(target.assignment_events.filter(division=membership.division).select_related('moderator', 'previous_moderator', 'actor')[:20])
        membership.assigned_students = Membership.objects.filter(division=membership.division, assigned_moderator=target, user__role=User.Role.STUDENT).select_related('user')
    return render(request, 'accounts/user_detail.html', {'target_user': target, 'memberships': memberships})


def _requested_membership(target, data):
    queryset = Membership.objects.select_related('division').filter(user=target)
    raw_id = data.get('division_id')
    if raw_id:
        try:
            division_id = int(raw_id)
        except (TypeError, ValueError, OverflowError):
            raise Http404
        if not 0 < division_id <= 9223372036854775807:
            raise Http404
        return get_object_or_404(queryset, division_id=division_id)
    choices = list(queryset[:2])
    if len(choices) != 1:
        raise Http404
    return choices[0]


@login_required
@require_POST
def application(request, pk):
    require_curator(request.user)
    target = get_object_or_404(User, pk=pk, role=User.Role.MODERATOR)
    membership = _requested_membership(target, request.POST)
    form = ApplicationDecisionForm(request.POST)
    if form.is_valid():
        try:
            result = decide_application(request.user, pk, form.cleaned_data['decision'], form.cleaned_data['comment'], division_id=membership.division_id)
        except ValidationError as error:
            messages.error(request, ' '.join(error.messages))
            if not User.objects.filter(pk=pk).exists():
                return redirect('accounts:users')
        else:
            if getattr(result, 'account_deleted', False):
                messages.success(request, 'Заявка отклонена. Новый аккаунт модератора удалён.')
                return redirect('accounts:users')
            if getattr(result, 'account_deactivated', False):
                messages.warning(request, 'Заявка отклонена. Аккаунт отключён; связанные работы и история защищены от удаления.')
            else:
                messages.success(request, 'Решение по заявке в разделе сохранено.')
    else:
        messages.error(request, 'Проверьте решение и пояснение. Максимальная длина — 3000 символов.')
    return redirect('accounts:user_detail', pk=pk)


@login_required
@require_POST
def assignment(request, pk):
    require_curator(request.user)
    target = get_object_or_404(User, pk=pk, role=User.Role.STUDENT)
    membership = _requested_membership(target, request.POST)
    form = AssignmentForm(request.POST, division=membership.division)
    if form.is_valid():
        try:
            assign_moderator(request.user, pk, form.cleaned_data['moderator'].pk, division_id=membership.division_id)
        except (ValidationError, User.DoesNotExist) as error:
            messages.error(request, ' '.join(error.messages) if isinstance(error, ValidationError) else 'Модератор недоступен.')
        else:
            messages.success(request, 'Назначение в разделе сохранено. Доступ к отправленным работам обновлён.')
    else:
        messages.error(request, 'Выберите активного модератора, одобренного в этом разделе.')
    return redirect('accounts:user_detail', pk=pk)


@login_required
@require_POST
def toggle_active(request, pk):
    require_curator(request.user)
    get_object_or_404(User, pk=pk)
    expected_active = request.POST.get('expected_active')
    if expected_active is not None and expected_active not in ('0', '1'):
        messages.error(request, 'Некорректное состояние учётной записи. Откройте подтверждение заново.')
        return redirect('accounts:user_detail', pk=pk)
    try:
        target = toggle_user_active(request.user, pk, None if expected_active is None else expected_active == '1')
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
    else:
        messages.success(request, 'Учётная запись активирована.' if target.is_active else 'Учётная запись деактивирована. Доступ к закрытым страницам отозван.')
    return redirect('accounts:user_detail', pk=pk)


@login_required
@sensitive_post_parameters('current_password')
@require_http_methods(['GET', 'POST'])
def profile(request):
    form = ProfileForm(request.POST or None, user=request.user)
    if request.method == 'POST' and form.is_valid():
        try:
            updated = update_profile(request.user, **form.cleaned_data)
        except ValidationError as error:
            if hasattr(error, 'message_dict'):
                for field, errors in error.message_dict.items():
                    for message in errors:
                        form.add_error(field if field in form.fields else None, message)
            else:
                for message in error.messages:
                    form.add_error(None, message)
        except IntegrityError:
            form.add_error('email', 'Этот адрес уже используется. Укажите другой.')
        else:
            request.user = updated
            messages.success(request, 'Профиль сохранён.')
            return redirect('accounts:profile')
    return render(request, 'accounts/profile.html', {'form': form, 'memberships': request.user.memberships.select_related('division', 'assigned_moderator'), 'available_division_count': accessible_divisions(request.user).count()})


@login_required
@require_safe
def active_confirmation(request, pk):
    require_curator(request.user)
    target = get_object_or_404(User, pk=pk)
    if target.role == User.Role.CURATOR:
        raise Http404
    return render(request, 'accounts/active_confirmation.html', {'target_user': target, 'assigned_memberships': Membership.objects.filter(assigned_moderator=target, user__role=User.Role.STUDENT, division__is_deleted=False).select_related('user', 'division')})


@login_required
@require_http_methods(['GET', 'POST'])
def choose_division(request):
    if request.user.role == User.Role.READER:
        raise PermissionDenied
    current = get_active_division(request)
    form = ChooseDivisionForm(request.POST or None, user=request.user, initial={'division': current})
    if request.method == 'POST' and form.is_valid():
        division = form.cleaned_data['division']
        request.session['active_division_id'] = division.pk
        messages.success(request, f'Выбран раздел «{division.name}».')
        return redirect('accounts:dashboard')
    return render(request, 'accounts/choose_division.html', {'form': form, 'available_divisions': accessible_divisions(request.user), 'selected_division': current, 'available_division_count': accessible_divisions(request.user).count()})


@login_required
@never_cache
@sensitive_post_parameters('archive_code')
@require_http_methods(['GET', 'POST'])
def join_division(request):
    if request.user.role == User.Role.CURATOR:
        raise Http404
    if request.user.role not in (User.Role.STUDENT, User.Role.MODERATOR):
        raise PermissionDenied
    preparing = request.method == 'POST' and request.POST.get('intent') == 'refresh_plan'
    planning_error = ''
    division = None
    if preparing:
        try:
            division = find_registration_division(request.POST.get('archive_code', '')[:200])
        except ValidationError as error:
            planning_error = ' '.join(error.messages)
        form = JoinDivisionForm(initial={name: request.POST.get(name, '') for name in ('archive_code', 'planned_section', 'planned_topic')}, user=request.user, division=division)
    else:
        form = JoinDivisionForm(request.POST or None, user=request.user)
    if request.method == 'POST' and not preparing and form.is_valid():
        try:
            membership = join_division_service(request.user, form.cleaned_data['archive_code'], planned_section=form.cleaned_data.get('planned_section'), planned_topic=form.cleaned_data.get('planned_topic'))
        except ValidationError as error:
            _plan_form_error(form, error)
        except IntegrityError:
            form.add_error('archive_code', 'Вы уже состоите в этом разделе.')
        else:
            request.session['active_division_id'] = membership.division_id
            messages.success(request, 'Вы присоединились к разделу.' if request.user.role == User.Role.STUDENT else 'Заявка модератора в этом разделе отправлена куратору.')
            return redirect('accounts:dashboard')
    return render(request, 'accounts/join_division.html', {'form': form, 'planning_error': planning_error, 'is_student': request.user.role == User.Role.STUDENT})


def _plan_form_error(form, error):
    if hasattr(error, 'message_dict'):
        for name, errors in error.message_dict.items():
            for message in errors:
                form.add_error(name if name in form.fields else None, message)
    else:
        form.add_error('archive_code', error)


@sensitive_post_parameters('archive_code')
@require_POST
def registration_plan(request):
    """Return only public taxonomy after validating the supplied enrollment code."""
    from django.core.cache import cache
    from django.utils.crypto import salted_hmac
    from archive.models import Section, Topic
    key = 'registration-plan:' + salted_hmac('registration-plan-limit', request.META.get('REMOTE_ADDR', 'unknown')).hexdigest()
    if cache.add(key, 1, timeout=60):
        count = 1
    else:
        try:
            count = cache.incr(key)
        except ValueError:
            cache.set(key, 1, timeout=60)
            count = 1
    if count > 30:
        response = JsonResponse({'error': 'Слишком много проверок кода. Подождите минуту.'}, status=429)
        response['Retry-After'] = '60'
    else:
        code = request.POST.get('archive_code', '')
        try:
            if not isinstance(code, str) or len(code) > 200:
                raise ValidationError('Код раздела недействителен или регистрация приостановлена.')
            division = find_registration_division(code)
        except ValidationError as error:
            response = JsonResponse({'error': ' '.join(error.messages)}, status=400)
        else:
            sections = list(Section.objects.filter(division=division, is_active=True, is_deleted=False).values('id', 'name'))
            topics = list(Topic.objects.filter(section_id__in=[item['id'] for item in sections], is_active=True, is_deleted=False).values('id', 'name', 'section_id')) if division.uses_topics else []
            response = JsonResponse({'categories': sections, 'topics': topics, 'uses_topics': division.uses_topics})
    response['Cache-Control'] = 'private, no-store, max-age=0'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
