from django import forms
from .models import ArchiveSettings, Division, Section, Topic, normalize_name


class ArchiveSettingsForm(forms.ModelForm):
    class Meta:
        model = ArchiveSettings
        fields = ['name', 'description', 'logo', 'theme', 'registration_open', 'allow_card_images']
        widgets = {'description': forms.Textarea(attrs={'rows': 7})}
        labels = {'registration_open': 'Разрешить вступление новых участников в организацию'}
        help_texts = {'logo': 'PNG, JPEG или WebP до 2 МиБ. SVG и анимация не поддерживаются.', 'registration_open': 'Разрешает новые аккаунты читателей и вступление учеников и модераторов. Коды и разрешение вступления в каждый раздел настраиваются отдельно.', 'allow_card_images': 'Если включить, перед публикацией нужна фотография 1200 × 675 пикселей. Отдельно можно запретить фотографии в настройках раздела. При выключении файлы сохраняются, фотографии скрываются.'}

    def clean(self):
        data = super().clean()
        for field in ['name', 'description']:
            if not (data.get(field) or '').strip():
                self.add_error(field, 'Заполните это поле.')
        return data

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.organization = instance.name
        instance.about = instance.description
        if commit:
            instance.save()
            self.save_m2m()
        return instance


class DivisionForm(forms.ModelForm):
    uses_topics = forms.TypedChoiceField(label='Категории раздела', choices=[('yes', 'С темами'), ('no', 'Без тем — работы сразу в категории')], coerce=lambda value: value == 'yes')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        value = self.instance.uses_topics if self.instance.pk else True
        self.initial['uses_topics'] = 'yes' if value else 'no'
        if self.is_bound and 'uses_topics' not in self.data:
            self.data = self.data.copy()
            self.data['uses_topics'] = self.initial['uses_topics']

    class Meta:
        model = Division
        fields = ['name', 'description', 'uses_topics', 'is_active', 'registration_open', 'allow_card_images']
        widgets = {'description': forms.Textarea(attrs={'rows': 5})}
        help_texts = {'uses_topics': 'Один режим для всех категорий раздела. Без тем работы публикуются непосредственно в категории. Прежние темы сохраняются в истории.'}

    def clean_name(self):
        name = ' '.join(self.cleaned_data['name'].strip().split())
        query = Division.objects.filter(normalized_name=normalize_name(name), is_deleted=False)
        if self.instance.pk:
            query = query.exclude(pk=self.instance.pk)
        if query.exists():
            raise forms.ValidationError('Раздел архива с таким названием уже существует.')
        return name


def clean_topic_lines(value, section=None):
    rows = [line.strip() for line in value.splitlines() if line.strip()]
    if len(rows) > 100:
        raise forms.ValidationError('Добавляйте не более 100 тем за один раз.')
    items, normalized = [], set()
    for line in rows:
        raw_name, separator, raw_description = line.partition('|')
        name = ' '.join(raw_name.strip().split())
        description = raw_description.strip()
        if not separator or not name or not description:
            raise forms.ValidationError('Для каждой темы укажите название и описание через вертикальную черту: Название | Описание.')
        if len(name) > 120 or len(description) > 2000:
            raise forms.ValidationError('Название темы должно быть до 120 символов, описание — до 2000.')
        key = normalize_name(name)
        if key in normalized:
            raise forms.ValidationError(f'В списке повторяется тема «{name}». Удалите повтор.')
        normalized.add(key)
        items.append({'name': name, 'description': description})
    if section:
        existing = set(Topic.objects.filter(section=section, is_deleted=False, normalized_name__in=normalized).values_list('normalized_name', flat=True))
        if existing:
            duplicate = next(item['name'] for item in items if normalize_name(item['name']) in existing)
            raise forms.ValidationError(f'Тема «{duplicate}» уже существует в этой категории, включая архивированные.')
    return items


class SectionForm(forms.ModelForm):
    uses_topics = forms.TypedChoiceField(label='Режим категорий всего раздела', choices=[('yes', 'С темами'), ('no', 'Без тем — работы сразу в категории')], coerce=lambda value: value == 'yes', help_text='Один режим действует для всех категорий выбранного раздела, включая существующие. Прежние темы сохраняются в истории.')
    topics = forms.CharField(label='Темы категории', required=False, max_length=100000, widget=forms.Textarea(attrs={'rows': 6}), help_text='Необязательно. По одной теме в строке: Название | Описание. Категория и все темы сохранятся вместе.')

    def __init__(self, *args, division=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['division'].queryset = Division.objects.filter(is_deleted=False)
        if division:
            self.fields['division'].initial = division.pk
        current_division = self.instance.division if self.instance.pk else division
        if not current_division and self.is_bound:
            try:
                current_division = Division.objects.filter(pk=self.data.get('division'), is_deleted=False).first()
            except (ValueError, TypeError, OverflowError):
                pass
        self.initial['uses_topics'] = 'yes' if not current_division or current_division.uses_topics else 'no'
        self.fields['uses_topics'].widget.attrs['data-division-topics-mode'] = ''
        if self.is_bound and 'uses_topics' not in self.data:
            self.data = self.data.copy()
            self.data['uses_topics'] = self.initial['uses_topics']
        if self.instance.pk:
            self.fields.pop('topics')
            self.fields.pop('uses_topics')
            self.fields['division'].disabled = True
            self.fields['division'].help_text = 'Раздел архива существующей категории сохраняется вместе с историей работ.'

    def clean_topics(self):
        return clean_topic_lines(self.cleaned_data.get('topics', ''))

    class Meta:
        model = Section
        fields = ['division', 'name', 'description', 'is_active', 'is_hidden']
        widgets = {'description': forms.Textarea(attrs={'rows': 4})}
        help_texts = {
            'is_active': 'Управляет приёмом новых работ от учеников.',
            'is_hidden': 'Скрывает категорию и её публикации из открытого архива. Подготовка и проверка работ продолжаются в кабинетах.',
        }

    def clean(self):
        data = super().clean()
        name, division = data.get('name', '').strip(), data.get('division')
        if not self.instance.pk and not data.get('uses_topics') and data.get('topics'):
            self.add_error('topics', 'В режиме без тем оставьте список тем пустым.')
        if division and name:
            query = Section.objects.filter(division=division, is_deleted=False, normalized_name=normalize_name(name))
            if self.instance.pk:
                query = query.exclude(pk=self.instance.pk)
            if query.exists():
                self.add_error('name', 'Категория с таким названием уже существует в этом разделе архива.')
        return data

    def save(self, commit=True):
        instance = super().save(commit=False)
        if commit:
            if not self.instance.pk and 'uses_topics' in self.cleaned_data:
                Division.objects.filter(pk=instance.division_id).update(uses_topics=self.cleaned_data['uses_topics'])
            instance.save()
            self.save_m2m()
        return instance


class TopicForm(forms.ModelForm):
    def __init__(self, *args, division=None, **kwargs):
        super().__init__(*args, **kwargs)
        query = Section.objects.filter(is_deleted=False, division__is_deleted=False, division__uses_topics=True)
        if division:
            query = query.filter(division=division)
        self.fields['section'].queryset = query.select_related('division')
        if self.instance.pk:
            self.fields['section'].disabled = True
            self.fields['section'].help_text = 'Категория существующей темы сохраняется, чтобы не менять историю прежних версий.'

    class Meta:
        model = Topic
        fields = ['section', 'name', 'description', 'is_active']
        widgets = {'description': forms.Textarea(attrs={'rows': 4})}

    def clean(self):
        data = super().clean()
        section = data.get('section')
        name = ' '.join((data.get('name') or '').strip().split())
        if section and name:
            query = Topic.objects.filter(section=section, is_deleted=False, normalized_name=normalize_name(name))
            if self.instance.pk:
                query = query.exclude(pk=self.instance.pk)
            if query.exists():
                self.add_error('name', 'Тема с таким названием уже существует в этой категории.')
        data['name'] = name
        return data


class BulkTopicsForm(forms.Form):
    names = forms.CharField(label='Темы — по одной в строке: Название | Описание', max_length=100000, widget=forms.Textarea(attrs={'rows': 9}), help_text='До 100 тем за раз. Название и описание обязательны. При ошибке весь список останется без изменений.')

    def __init__(self, *args, section, **kwargs):
        self.section = section
        super().__init__(*args, **kwargs)

    def clean_names(self):
        items = clean_topic_lines(self.cleaned_data['names'], self.section)
        if not items:
            raise forms.ValidationError('Введите хотя бы одну тему с описанием.')
        return items


class DeleteConfirmationForm(forms.Form):
    confirm = forms.BooleanField(label='Подтверждаю удаление и скрытие связанных публикаций из открытого доступа')


class RememberCodeForm(forms.Form):
    current_code = forms.CharField(label='Сохранённый действующий код', max_length=256, widget=forms.PasswordInput, help_text='Если прежний код у вас записан, введите его один раз. После проверки его можно будет смотреть здесь без замены.')

    def __init__(self, *args, division, **kwargs):
        self.division = division
        super().__init__(*args, **kwargs)

    def clean_current_code(self):
        value = self.cleaned_data['current_code']
        if not self.division.remember_registration_code(value):
            raise forms.ValidationError('Код не совпадает с действующим. Ничего не изменено.')
        return value
