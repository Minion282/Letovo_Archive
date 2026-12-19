from django import forms
from django.db.models import Q
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from archive.models import Section, Topic, Division
from .models import WorkDraft, ModerationDecision
from .validators import validate_document
from .document import clean_document, clean_annotations, validate_review, document_plain_text, plain_document


def normalize_keywords(value):
    words = []
    seen = set()
    for word in value.replace(';', ',').split(','):
        word = word.strip()
        if not word:
            continue
        if len(word) > min(getattr(settings, 'MAX_KEYWORD_LENGTH', 50), 50):
            raise ValidationError(f"Одно ключевое слово должно содержать не более {min(getattr(settings, 'MAX_KEYWORD_LENGTH', 50), 50)} символов.")
        if word.casefold() not in seen:
            seen.add(word.casefold())
            words.append(word)
    if len(words) > min(getattr(settings, 'MAX_KEYWORDS', 12), 12):
        raise ValidationError(f"Укажите не более {min(getattr(settings, 'MAX_KEYWORDS', 12), 12)} ключевых слов.")
    return ', '.join(words)


class DraftForm(forms.ModelForm):
    document_body = forms.JSONField(required=False, widget=forms.HiddenInput)
    document_comments = forms.JSONField(required=False, widget=forms.HiddenInput)
    document_plain_text = forms.CharField(label='Обычный текст работы', required=False, max_length=200000, widget=forms.Textarea(attrs={'rows':18}))
    document_plain_mode = forms.BooleanField(required=False, widget=forms.HiddenInput)
    main_file = forms.FileField(label='Файл материала', required=False, widget=forms.FileInput(attrs={'accept': '.pdf,.docx,.pptx'}))
    use_account_name = forms.BooleanField(label='Использовать моё имя из профиля как публичное имя автора', required=False)
    public_author_consent = forms.BooleanField(label='Разрешаю публиковать имя, введённое вручную', required=False)
    expected_revision = forms.IntegerField(widget=forms.HiddenInput, min_value=0)
    attachments = forms.JSONField(required=False, widget=forms.HiddenInput)
    cover_image = forms.UUIDField(required=False, widget=forms.HiddenInput)
    metadata_comments = forms.JSONField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = WorkDraft
        fields = ['title', 'abstract', 'kind', 'research_year', 'section', 'topic', 'keywords', 'public_author', 'main_file']
        labels = {'section': 'Категория', 'topic': 'Тема'}
        widgets = {'abstract': forms.Textarea(attrs={'rows': 6}), 'keywords': forms.TextInput(attrs={'placeholder': 'история, общество, культура'})}
        help_texts = {'public_author': 'Можно указать другое публичное имя или оставить пустым. Если выбрано имя из профиля, используется оно.'}

    def __init__(self, *args, user=None, division=None, **kwargs):
        self.user = user
        self.division = division
        super().__init__(*args, **kwargs)
        if self.division is None:
            self.division = self.instance.work.division if self.instance.work_id else Division.objects.filter(is_deleted=False).order_by('order', 'pk').first()
        self.initial.setdefault('document_body', self.instance.body or {})
        self.initial.setdefault('document_comments', self.instance.annotations or [])
        self.initial.setdefault('document_plain_text', document_plain_text(self.instance.body))
        self.fields['kind'].choices=[('RESEARCH','Исследование'),('MATERIAL','Материал')]
        if self.initial.get('kind')=='PROJECT' or (not self.is_bound and self.instance.kind=='PROJECT'):
            self.initial['kind']='RESEARCH'
        self.initial.setdefault('attachments',getattr(self.instance,'attachments',[]) or [])
        self.initial.setdefault('cover_image',getattr(self.instance,'cover_image_id',None))
        self.initial.setdefault('metadata_comments',getattr(self.instance,'metadata_comments',[]) or [])
        self.account_name = self._account_name()
        current_year = timezone.localdate().year
        self.fields['title'].help_text = f"До {settings.RESEARCH_TITLE_MAX_LENGTH} символов. Черновик можно сохранить неполным."
        self.fields['abstract'].help_text = f"До {settings.RESEARCH_ABSTRACT_MAX_LENGTH} символов. Кратко опишите вопрос, метод и выводы."
        self.fields['keywords'].help_text = f"До {min(settings.MAX_KEYWORDS, 12)} слов или выражений, каждое до {min(settings.MAX_KEYWORD_LENGTH, 50)} символов; разделяйте запятыми."
        self.fields['research_year'].label = 'Год работы'
        self.fields['research_year'].help_text = f'Год подготовки исследования, от 1900 до {current_year}. Дата публикации будет указана отдельно.'
        self.fields['research_year'].widget.attrs.update({'min': 1900, 'max': current_year, 'inputmode': 'numeric'})
        if self.initial.get('research_year') is None:
            self.initial['research_year'] = current_year
        if self.is_bound:
            self.data = self.data.copy()
            for name, fallback in [('document_body', self.instance.body or {}), ('document_comments', self.instance.annotations or []),('attachments',getattr(self.instance,'attachments',[]) or []),('metadata_comments',getattr(self.instance,'metadata_comments',[]) or [])]:
                key = self.add_prefix(name)
                if key not in self.data:
                    import json
                    self.data[key] = json.dumps(fallback, ensure_ascii=False)
            if self.add_prefix('cover_image') not in self.data:
                self.data[self.add_prefix('cover_image')]=getattr(self.instance,'cover_image_id',None) or ''
            comments_key=self.add_prefix('metadata_comments')
            if hasattr(self.data,'getlist'):
                resolved=set(self.data.getlist('resolved_metadata_comment'))
                if resolved:
                    import json
                    original=getattr(self.instance,'metadata_comments',[]) or []
                    self.data[comments_key]=json.dumps([dict(item,resolved=item.get('resolved',False) or item['id'] in resolved) for item in original],ensure_ascii=False)
            kind_key=self.add_prefix('kind')
            if kind_key not in self.data:self.data[kind_key]='RESEARCH' if self.instance.kind=='PROJECT' else self.instance.kind or 'RESEARCH'
            year_key = self.add_prefix('research_year')
            if year_key not in self.data:
                self.data[year_key] = self.instance.research_year or current_year
            if self._uses_account_name():
                self.data[self.add_prefix('public_author')] = self.account_name
        curator = bool(self.user and self.user.role == 'CURATOR')
        student = bool(self.user and self.user.role == 'STUDENT')
        self.fields['section'].queryset = Section.objects.filter(division=self.division).filter(
            (Q(is_deleted=False) | Q(pk=self.instance.section_id)) if curator else Q(is_active=True, is_deleted=False),
        )
        section_id = self.data.get(self.add_prefix('section')) if self.is_bound else self.initial.get('section')
        try:
            section_id = int(getattr(section_id, 'pk', section_id))
        except (TypeError, ValueError, OverflowError):
            section_id = None
        if section_id and self.fields['section'].queryset.filter(pk=section_id).exists():
            self.fields['topic'].queryset = Topic.objects.filter(section_id=section_id, section__division=self.division).filter(Q(is_active=True,is_deleted=False) | (Q(pk=self.instance.topic_id) if curator else Q(pk__isnull=True)))
        else:
            self.fields['topic'].queryset = Topic.objects.none()
        if student or not getattr(self.division,'uses_topics',True):
            self.fields['topic'].widget=forms.HiddenInput()
            if self.is_bound:self.data[self.add_prefix('topic')]=''
            self.initial['topic']=None
        self.fields['main_file'].help_text = f"Обязателен перед отправкой материала. PDF, DOCX или PPTX, до {settings.MAX_UPLOAD_BYTES // (1024 * 1024)} МиБ. Загрузите материал, разрешённый для открытого доступа."
        self.fields['topic'].help_text = 'Сначала выберите категорию. Тема необязательна.'
        self.fields['section'].empty_label = 'Выберите категорию'
        self.fields['topic'].empty_label = 'Без темы'
        self.fields['topic'].error_messages['invalid_choice'] = 'Выберите активную тему выбранной категории или оставьте поле пустым.'
        self.fields['section'].widget.attrs['data-section-select'] = ''
        if not self.fields['topic'].widget.is_hidden:
            self.fields['topic'].widget.attrs['data-topic-select'] = ''
        if not section_id:
            self.fields['topic'].widget.attrs['disabled'] = 'disabled'
        self.fields['public_author'].widget.attrs['data-public-author'] = ''
        self.fields['use_account_name'].widget.attrs['data-use-account-name'] = ''
        self.fields['use_account_name'].help_text = 'Отметка означает согласие показать это имя всем посетителям после публикации.'

    def _account_name(self):
        if not self.user or not getattr(self.user, 'is_authenticated', False):
            return ''
        return get_user_model().objects.filter(pk=self.user.pk, is_active=True).values_list('full_name', flat=True).first() or ''

    def _uses_account_name(self):
        value = self.fields['use_account_name'].widget.value_from_datadict(self.data, self.files, self.add_prefix('use_account_name'))
        return self.fields['use_account_name'].to_python(value)

    def clean_title(self):
        value = self.cleaned_data['title'].strip()
        if len(value) > min(getattr(settings, 'RESEARCH_TITLE_MAX_LENGTH', 255), 255):
            raise ValidationError('Название превышает настроенное ограничение длины.')
        return value

    def clean_abstract(self):
        value = self.cleaned_data['abstract'].strip()
        if len(value) > min(getattr(settings, 'RESEARCH_ABSTRACT_MAX_LENGTH', 10000), 10000):
            raise ValidationError('Аннотация превышает настроенное ограничение длины.')
        return value

    def clean_research_year(self):
        value = self.cleaned_data.get('research_year')
        if value is not None and not 1900 <= value <= timezone.localdate().year:
            raise ValidationError('Укажите год работы от 1900 до текущего года.')
        return value

    def clean_keywords(self):
        return normalize_keywords(self.cleaned_data['keywords'])

    def clean_public_author(self):
        return self.cleaned_data['public_author'].strip()

    def clean_main_file(self):
        uploaded = self.cleaned_data.get('main_file')
        if isinstance(uploaded, UploadedFile):
            uploaded.validated_document = validate_document(uploaded)
        return uploaded

    def clean(self):
        cleaned = super().clean()
        try:
            if cleaned.get('document_plain_mode') and cleaned.get('kind') != 'MATERIAL':
                annotations = [dict(item, resolved=True) for item in clean_annotations(self.instance.annotations or [])]
                body = plain_document(cleaned.get('document_plain_text') or '')
            else:
                annotations = clean_annotations(cleaned.get('document_comments') or [])
                if cleaned.get('kind') == 'MATERIAL':
                    selected = self.data.getlist('resolved_document_comment') if hasattr(self.data, 'getlist') else self.data.get('resolved_document_comment', [])
                    selected = {selected} if isinstance(selected, str) else set(selected)
                    if selected - {item['id'] for item in annotations}:
                        raise ValidationError('Замечания уже изменились. Обновите страницу работы.')
                    annotations = [dict(item, resolved=item['resolved'] or item['id'] in selected) for item in annotations]
                body = clean_document(cleaned.get('document_body') or {}, work=self.instance.work if self.instance.work_id else None,
                                      annotations=annotations, require_comment_anchors=False)
            cleaned['body'] = body
            cleaned['annotations'] = annotations
        except ValidationError as exc:
            self.add_error('document_body', exc)
        from .review_fields import clean_metadata_comments
        try:cleaned['metadata_comments']=clean_metadata_comments(cleaned.get('metadata_comments') or [])
        except ValidationError as exc:self.add_error('metadata_comments',exc)
        section = cleaned.get('section')
        topic = cleaned.get('topic')
        if topic and (not section or topic.section_id != section.pk):
            self.add_error('topic', 'Тема должна принадлежать выбранной категории.')
        if cleaned.get('use_account_name'):
            name = self._account_name().strip()
            if not name:
                self.add_error('use_account_name', 'Не удалось получить имя активного пользователя из профиля.')
            cleaned['public_author'] = name
        elif cleaned.get('public_author') and not cleaned.get('public_author_consent'):
            self.add_error('public_author_consent', 'Подтвердите согласие на публикацию имени или оставьте имя пустым.')
        return cleaned


class SubmitForm(forms.Form):
    expected_revision = forms.IntegerField(widget=forms.HiddenInput, min_value=0)
    confirm = forms.BooleanField(label='Подтверждаю, что работу, файлы и выбранное имя автора можно публиковать после проверки.')

    def __init__(self, *args, select_current=False, **kwargs):
        super().__init__(*args, **kwargs)
        if select_current:
            self.fields['confirm'].label = (
                'Выбираю эту работу текущей и подтверждаю, что её текст, файлы и указанное имя автора можно публиковать после проверки.'
            )


class ApprovedPublicationForm(forms.Form):
    version_pk = forms.UUIDField(widget=forms.HiddenInput)
    topic = forms.ModelChoiceField(label='Тема', queryset=Topic.objects.none(), empty_label='Выберите тему')

    def __init__(self, *args, work, **kwargs):
        super().__init__(*args, **kwargs)
        if work.division.uses_topics:
            self.fields['topic'].queryset = Topic.objects.filter(
                section_id=work.current_version.section_id, section__is_deleted=False, is_active=True, is_deleted=False,
            )
        else:
            del self.fields['topic']


class DecisionForm(forms.Form):
    review_title=forms.CharField(label='Название',max_length=255)
    review_abstract=forms.CharField(label='Аннотация',max_length=10000,widget=forms.Textarea(attrs={'rows':5}))
    review_kind=forms.ChoiceField(label='Тип работы',choices=[('RESEARCH','Исследование'),('MATERIAL','Материал')])
    review_research_year=forms.IntegerField(label='Год работы',min_value=1900)
    review_section=forms.ModelChoiceField(label='Категория',queryset=Section.objects.none())
    review_topic=forms.ModelChoiceField(label='Тема',queryset=Topic.objects.none(),required=False,empty_label='Без темы')
    review_keywords=forms.CharField(label='Ключевые слова',max_length=1000)
    review_cover_image=forms.UUIDField(required=False,widget=forms.HiddenInput)
    document_body=forms.JSONField(required=False,widget=forms.HiddenInput)
    document_comments=forms.JSONField(required=False,widget=forms.HiddenInput)
    metadata_comments=forms.JSONField(required=False,widget=forms.HiddenInput)
    version_pk=forms.UUIDField(widget=forms.HiddenInput)
    action=forms.ChoiceField(label='Решение',choices=[
        (value, label) for value, label in ModerationDecision.Action.choices
        if value != ModerationDecision.Action.APPROVED_PENDING_TOPIC
    ])
    comment=forms.CharField(label='Общий комментарий или причина',required=False,max_length=5000,widget=forms.Textarea(attrs={'rows':5}))
    confirm=forms.BooleanField(label='Подтверждаю решение по работе')

    def __init__(self,*args,work=None,source=None,**kwargs):
        from .review_fields import FIELD_LABELS, NEW_COMMENT_FIELDS
        self.work=work
        self.source=source if source is not None else (work.current_version.body if work and work.current_version_id else {})
        super().__init__(*args,**kwargs)
        snapshot=work.current_version if work and work.current_version_id else None
        self.fields['review_section'].widget.attrs['data-section-select']=''
        self.fields['review_topic'].widget.attrs['data-topic-select']=''
        self.fields['review_research_year'].max_value=timezone.localdate().year
        self.fields['review_research_year'].widget.attrs.update(min=1900,max=timezone.localdate().year)
        self.fields['review_title'].help_text='Правки сохранятся отдельной версией вместе с решением. Исходная версия автора останется в истории.'
        self.comment_targets={name:FIELD_LABELS[name] for name in NEW_COMMENT_FIELDS}
        if snapshot:
            from .assets_models import WorkAttachment
            names={str(item.pk):item.original_name for item in WorkAttachment.objects.filter(work=work,pk__in=snapshot.attachments or [])}
            self.comment_targets.update({'attachment:'+str(identity):'Дополнительный материал: '+names.get(str(identity),'Файл') for identity in snapshot.attachments or []})
            self.fields['review_section'].queryset=Section.objects.filter(division=work.division).filter(Q(is_deleted=False)|Q(pk=snapshot.section_id))
            data_section=self.data.get('review_section',snapshot.section_id) if self.is_bound else snapshot.section_id
            try:data_section=int(data_section)
            except (ValueError,TypeError):data_section=None
            self.fields['review_topic'].queryset=Topic.objects.filter(section_id=data_section,section__division=work.division).filter(Q(is_active=True,is_deleted=False)|Q(pk=snapshot.topic_id))
            for name in ('title','abstract','kind','research_year','section','topic','keywords','cover_image'):
                value=getattr(snapshot,name+'_id',None) if name in ('section','topic','cover_image') else getattr(snapshot,name)
                if name=='kind' and value=='PROJECT':value='RESEARCH'
                self.initial.setdefault('review_'+name, value if name != 'research_year' or value is not None else timezone.localdate().year)
            if not getattr(work.division,'uses_topics',True):self.fields['review_topic'].widget=forms.HiddenInput()
        for target,label in self.comment_targets.items():
            self.fields[self.comment_field_name(target)]=forms.CharField(label='Замечание: '+label,required=False,max_length=3000,widget=forms.Textarea(attrs={'rows':2,'placeholder':'Можно оставить замечание вместо изменения поля'}))
        self.initial.setdefault('document_body',self.source)
        self.initial.setdefault('document_comments',[])
        self.initial.setdefault('metadata_comments',[])
        if self.is_bound:
            import json
            self.data=self.data.copy()
            if snapshot:
                for name in ('title','abstract','kind','research_year','section','topic','keywords','cover_image'):
                    key='review_'+name
                    if key not in self.data:self.data[key]=self.initial.get(key) or ''
            for name,fallback in [('document_body',self.source),('document_comments',[]),('metadata_comments',[])]:
                if name not in self.data:self.data[name]=json.dumps(fallback,ensure_ascii=False)
            if work and not getattr(work.division,'uses_topics',True):self.data['review_topic']=''

    @staticmethod
    def comment_field_name(target):return 'field_comment_'+target.replace(':','_').replace('-','_')

    def clean_review_keywords(self):return normalize_keywords(self.cleaned_data['review_keywords'])

    def clean_review_research_year(self):
        year = self.cleaned_data['review_research_year']
        if year > timezone.localdate().year:
            raise ValidationError('Год работы не может быть позже текущего.')
        return year

    def clean(self):
        from uuid import uuid4
        from .review_fields import clean_new_metadata_comments
        cleaned=super().clean();cleaned['comment']=(cleaned.get('comment') or '').strip()
        if any(key.startswith('field_comment_') and key not in self.fields and str(value).strip() for key, value in self.data.items()):
            self.add_error(None, 'Замечания к этому полю больше не используются. Измените значение поля или оставьте общий комментарий.')
        try:
            body,annotations=validate_review(cleaned.get('document_body') or {},cleaned.get('document_comments') or [],self.source,self.work)
            if cleaned.get('action')!='CHANGES_REQUESTED' and annotations:raise ValidationError('Замечания к выделениям доступны при возврате на доработку.')
            cleaned['annotated_body']=body;cleaned['annotations']=annotations
        except ValidationError as exc:self.add_error('document_body',exc)
        try:
            comments=clean_new_metadata_comments(cleaned.get('metadata_comments') or [],self.work.current_version if self.work else None)
            for target in self.comment_targets:
                text=cleaned.get(self.comment_field_name(target),'').strip()
                if text and not any(item['field']==target and item['text']==text for item in comments):comments.append({'id':str(uuid4()),'field':target,'text':text,'resolved':False})
            cleaned['metadata_comments']=clean_new_metadata_comments(comments,self.work.current_version if self.work else None)
            if comments and cleaned.get('action')!='CHANGES_REQUESTED':raise ValidationError('Замечания к полям и материалам доступны при возврате на доработку.')
        except ValidationError as exc:self.add_error('metadata_comments',exc)
        section=cleaned.get('review_section');topic=cleaned.get('review_topic')
        if topic and (not section or topic.section_id!=section.pk):self.add_error('review_topic','Тема должна принадлежать выбранной категории.')
        if cleaned.get('action') in ('REJECTED','CHANGES_REQUESTED') and not cleaned['comment']:self.add_error('comment','Укажите общий комментарий к решению.')
        return cleaned


class DeleteWorkForm(forms.Form):
    expected_revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    expected_status = forms.CharField(widget=forms.HiddenInput)
    confirm = forms.BooleanField(label='Понимаю, что работа, все её версии, замечания и файлы будут удалены без возможности восстановления в приложении')


class VisibilityForm(forms.Form):
    expected_status = forms.CharField(widget=forms.HiddenInput)
    action = forms.ChoiceField(label='Действие', choices=[('withdraw','Снять с публикации'),('restore','Восстановить публикацию')])
    reason = forms.CharField(label='Причина снятия', required=False, max_length=5000, widget=forms.Textarea(attrs={'rows':4}))
    confirm = forms.BooleanField(label='Подтверждаю изменение публичной видимости')

    def __init__(self,*args,action=None,**kwargs):
        super().__init__(*args,**kwargs)
        if action in ('withdraw','restore'):
            self.fields['action'].choices=[(action,'Снять с публикации' if action=='withdraw' else 'Восстановить публикацию')]
            self.fields['action'].widget=forms.HiddenInput()
            self.fields['reason'].label='Причина снятия' if action=='withdraw' else 'Комментарий к восстановлению (необязательно)'
            self.fields['confirm'].label='Подтверждаю снятие с публикации' if action=='withdraw' else 'Подтверждаю восстановление публикации'

    def clean(self):
        cleaned = super().clean()
        cleaned['reason'] = cleaned.get('reason','').strip()
        if cleaned.get('action') == 'withdraw' and not cleaned['reason']:
            self.add_error('reason','Укажите причину снятия с публикации.')
        return cleaned
