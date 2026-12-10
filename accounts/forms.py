import hmac
from django import forms
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.exceptions import ValidationError
from .models import User
from archive.models import Section, Topic


class LoginForm(AuthenticationForm):
    username = forms.EmailField(label='Электронная почта', widget=forms.EmailInput(attrs={'autocomplete': 'username'}))
    password = forms.CharField(label='Пароль', strip=False, widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}))

    def clean_username(self):
        return self.cleaned_data['username'].strip().lower()


class PublicationPlanMixin:
    def _prepare_plan_fields(self, division=None):
        self.division = division
        if self.role != User.Role.STUDENT:
            return
        code = self.data.get(self.add_prefix('archive_code')) if self.is_bound else self.initial.get('archive_code')
        if self.division is None and code:
            from .services import find_registration_division
            try:
                self.division = find_registration_division(code)
            except ValidationError:
                pass
        sections = Section.objects.filter(division=self.division, is_active=True, is_deleted=False) if self.division else Section.objects.none()
        self.fields['planned_section'] = forms.ModelChoiceField(label='Планируемая категория', queryset=sections, required=False, empty_label='Выберите категорию')
        self.fields['planned_topic'] = forms.ModelChoiceField(label='Планируемая тема', queryset=Topic.objects.none(), required=False, empty_label='Выберите тему')
        available = list(sections[:2])
        selected = self.data.get(self.add_prefix('planned_section')) if self.is_bound else self.initial.get('planned_section')
        if len(available) == 1:
            self.initial['planned_section'] = available[0].pk
            if not selected:
                selected = available[0].pk
            self.fields['planned_section'].widget = forms.HiddenInput()
        try:
            selected_section = sections.filter(pk=getattr(selected, 'pk', selected)).first() if selected else None
        except (ValueError, TypeError, OverflowError):
            selected_section = None
        self.plan_uses_topics = bool(self.division and getattr(self.division, 'uses_topics', True))
        if selected_section and self.plan_uses_topics:
            self.fields['planned_topic'].queryset = Topic.objects.filter(section=selected_section, is_active=True, is_deleted=False)
        if self.division and not self.plan_uses_topics:
            self.fields['planned_topic'].widget = forms.HiddenInput()
            self.fields['planned_topic'].disabled = True
            self.initial['planned_topic'] = None
            self.fields['planned_topic'].disabled = True
            self.fields['planned_topic'].initial = None
        self.fields['archive_code'].widget.attrs['data-plan-code'] = ''
        self.fields['planned_section'].widget.attrs['data-plan-section'] = ''
        self.fields['planned_topic'].widget.attrs['data-plan-topic'] = ''
        self.plan_category = available[0] if len(available) == 1 else None
        self.order_fields(['full_name', 'email', 'school_class', 'password1', 'password2', 'archive_code', 'planned_section', 'planned_topic'])

    def _clean_publication_plan(self, cleaned):
        if self.role != User.Role.STUDENT or not self.division:
            return
        from .services import validate_publication_plan
        try:
            section, topic = validate_publication_plan(self.division, cleaned.get('planned_section'), cleaned.get('planned_topic'))
        except ValidationError as error:
            if hasattr(error, 'message_dict'):
                for field, errors in error.message_dict.items():
                    for item in errors:
                        self.add_error(field, item)
            else:
                self.add_error(None, error)
        else:
            cleaned['planned_section'], cleaned['planned_topic'] = section, topic


class RegistrationForm(PublicationPlanMixin, UserCreationForm):
    email = forms.EmailField(label='Электронная почта')
    full_name = forms.CharField(label='ФИО', max_length=200)
    school_class = forms.CharField(label='Класс или год обучения', max_length=40, required=False)
    archive_code = forms.CharField(label='Код раздела', max_length=200, widget=forms.PasswordInput(render_value=True))

    class Meta:
        model = User
        fields = ['full_name', 'email', 'school_class']

    def __init__(self, *args, role=User.Role.STUDENT, division=None, **kwargs):
        self.role = role
        super().__init__(*args, **kwargs)
        self.fields['password1'].label = 'Пароль'
        self.fields['password2'].label = 'Подтверждение пароля'
        if role == User.Role.STUDENT:
            self.fields['school_class'].required = True
        else:
            self.fields.pop('school_class')
        self._prepare_plan_fields(division)

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError('Учётная запись с такой электронной почтой уже существует.')
        return email

    def clean_archive_code(self):
        from .services import find_registration_division
        code = self.cleaned_data['archive_code']
        self.division = find_registration_division(code)
        return code

    def clean(self):
        cleaned = super().clean()
        self._clean_publication_plan(cleaned)
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = self.role
        user.email = self.cleaned_data['email']
        user.full_name = self.cleaned_data['full_name'].strip()
        user.school_class = self.cleaned_data.get('school_class', '').strip()
        user.is_active = True
        if commit:
            user.save()
        return user


class ReaderRegistrationForm(RegistrationForm):
    """Public reading account: no enrollment or publication permissions."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, role=User.Role.READER, **kwargs)
        self.fields.pop('archive_code')


class CuratorRegistrationForm(RegistrationForm):
    setup_token = forms.CharField(label='Установочный токен экземпляра', max_length=512, widget=forms.PasswordInput, help_text='Секрет из локальной конфигурации сервера. Это не код регистрации архива.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, role=User.Role.CURATOR, **kwargs)
        self.fields.pop('archive_code')

    def clean_setup_token(self):
        supplied = self.cleaned_data['setup_token'].encode('utf-8')
        expected = settings.SETUP_TOKEN.encode('utf-8')
        if not expected or not hmac.compare_digest(supplied, expected):
            raise ValidationError('Неверный установочный токен.')
        return ''


class ApplicationDecisionForm(forms.Form):
    division_id = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput)
    decision = forms.ChoiceField(label='Решение', choices=[('APPROVED', 'Одобрить'), ('REJECTED', 'Отклонить')])
    comment = forms.CharField(label='Личное пояснение заявителю', widget=forms.Textarea(attrs={'rows': 4}), max_length=3000, required=False)


class AssignmentForm(forms.Form):
    division_id = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput)
    moderator = forms.ModelChoiceField(label='Модератор', queryset=User.objects.none(), empty_label='Выберите модератора')

    def __init__(self, *args, division=None, **kwargs):
        super().__init__(*args, **kwargs)
        if division is not None:
            self.fields['moderator'].queryset = User.objects.filter(role=User.Role.MODERATOR, is_active=True, memberships__division=division, memberships__moderator_status=User.ModeratorStatus.APPROVED).distinct()


class ProfileForm(forms.Form):
    full_name = forms.CharField(label='ФИО', max_length=200, widget=forms.TextInput(attrs={'autocomplete': 'name'}))
    email = forms.EmailField(label='Электронная почта', widget=forms.EmailInput(attrs={'autocomplete': 'email'}))
    school_class = forms.CharField(label='Класс или год обучения', max_length=40)
    current_password = forms.CharField(
        label='Текущий пароль', required=False, strip=False,
        widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}),
        help_text='Нужен только при изменении электронной почты.',
    )

    def __init__(self, *args, user, **kwargs):
        self.user = user
        kwargs.setdefault('initial', {'full_name': user.full_name, 'email': user.email, 'school_class': user.school_class})
        super().__init__(*args, **kwargs)
        if user.role != User.Role.STUDENT:
            self.fields.pop('school_class')

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.user.pk).exists():
            raise ValidationError('Этот адрес уже используется. Укажите другой.')
        return email



class JoinDivisionForm(PublicationPlanMixin, forms.Form):
    archive_code = forms.CharField(label='Код раздела', max_length=200, widget=forms.PasswordInput(render_value=True), help_text='Получите код у куратора. Для нового раздела не нужна вторая учётная запись.')

    def __init__(self, *args, user=None, division=None, **kwargs):
        self.role = user.role if user else User.Role.MODERATOR
        super().__init__(*args, **kwargs)
        self._prepare_plan_fields(division)

    def clean_archive_code(self):
        from .services import find_registration_division
        code = self.cleaned_data['archive_code']
        self.division = find_registration_division(code)
        return code

    def clean(self):
        cleaned = super().clean()
        self._clean_publication_plan(cleaned)
        return cleaned


class ConnectArchiveForm(JoinDivisionForm):
    school_class = forms.CharField(label='Класс или год обучения', max_length=40)

    def __init__(self, *args, role, division=None, **kwargs):
        super().__init__(*args, division=division, **kwargs)
        self.role = role
        if role != User.Role.STUDENT:
            self.fields.pop('school_class')
        self._prepare_plan_fields(division)


class ChooseDivisionForm(forms.Form):
    division = forms.ModelChoiceField(label='Раздел', queryset=User.objects.none(), empty_label='Выберите раздел')

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        from .scope import accessible_divisions
        self.fields['division'].queryset = accessible_divisions(user)
