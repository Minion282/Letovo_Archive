import hmac
from django import forms
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.exceptions import ValidationError
from archive.models import Division
from .models import User


class LoginForm(AuthenticationForm):
    username = forms.EmailField(label='Электронная почта', widget=forms.EmailInput(attrs={'autocomplete': 'username'}))
    password = forms.CharField(label='Пароль', strip=False, widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}))

    def clean_username(self):
        return self.cleaned_data['username'].strip().lower()


class RegistrationForm(UserCreationForm):
    email = forms.EmailField(label='Электронная почта')
    full_name = forms.CharField(label='ФИО', max_length=200)
    school_class = forms.CharField(label='Класс или год обучения', max_length=40, required=False)
    archive_code = forms.CharField(label='Код раздела', max_length=200, widget=forms.PasswordInput)

    class Meta:
        model = User
        fields = ['full_name', 'email', 'school_class']

    def __init__(self, *args, role=User.Role.STUDENT, **kwargs):
        self.role = role
        super().__init__(*args, **kwargs)
        self.fields['password1'].label = 'Пароль'
        self.fields['password2'].label = 'Подтверждение пароля'
        if role == User.Role.STUDENT:
            self.fields['school_class'].required = True
        else:
            self.fields.pop('school_class')

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError('Учётная запись с такой электронной почтой уже существует.')
        return email

    def clean_archive_code(self):
        from .services import find_registration_division
        code = self.cleaned_data['archive_code']
        find_registration_division(code)
        return code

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


class AssignmentWorkField(forms.ModelChoiceField):
    def label_from_instance(self, work):
        from research.access import assignment_metadata
        metadata = assignment_metadata(work)
        return f'{metadata.section.name} — {metadata.title}'


class AssignmentForm(forms.Form):
    division_id = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput)
    work = AssignmentWorkField(label='Работа в открытой категории', queryset=User.objects.none(), empty_label='Выберите работу')
    moderator = forms.ModelChoiceField(label='Модератор', queryset=User.objects.none(), empty_label='Выберите модератора')

    def __init__(self, *args, membership, **kwargs):
        super().__init__(*args, **kwargs)
        from research.access import works_for_assignment
        self.fields['work'].queryset = works_for_assignment(membership.user, membership.division)
        if membership.moderator_request_title:
            self.fields['work'].required = False
            self.fields['work'].empty_label = 'Использовать данные заявки'
        self.fields['moderator'].queryset = User.objects.filter(
            role=User.Role.MODERATOR, is_active=True, memberships__division=membership.division,
            memberships__moderator_status=User.ModeratorStatus.APPROVED,
        ).distinct()

    def work_previews(self):
        from research.access import assignment_metadata
        for work in self.fields['work'].queryset:
            yield assignment_metadata(work)


class ModeratorRequestForm(forms.Form):
    title = forms.CharField(label='Название работы', max_length=255)
    abstract = forms.CharField(label='Аннотация работы', max_length=10000, widget=forms.Textarea(attrs={'rows': 6}))


class ResetModeratorsForm(forms.Form):
    division = forms.ModelChoiceField(label='Раздел архива', queryset=Division.objects.none(), empty_label='Выберите раздел')
    confirm = forms.BooleanField(label='Подтверждаю сброс назначений в выбранном разделе')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['division'].queryset = Division.objects.filter(is_active=True, is_deleted=False)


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



class JoinDivisionForm(forms.Form):
    archive_code = forms.CharField(label='Код раздела', max_length=200, widget=forms.PasswordInput, help_text='Получите код у куратора.')

    def clean_archive_code(self):
        from .services import find_registration_division
        code = self.cleaned_data['archive_code']
        find_registration_division(code)
        return code


class ConnectArchiveForm(JoinDivisionForm):
    school_class = forms.CharField(label='Класс или год обучения', max_length=40)

    def __init__(self, *args, role, **kwargs):
        super().__init__(*args, **kwargs)
        if role != User.Role.STUDENT:
            self.fields.pop('school_class')


class ChooseDivisionForm(forms.Form):
    division = forms.ModelChoiceField(label='Раздел', queryset=User.objects.none(), empty_label='Выберите раздел')

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        from .scope import accessible_divisions
        self.fields['division'].queryset = accessible_divisions(user)
