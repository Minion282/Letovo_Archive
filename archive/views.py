import secrets
from pathlib import Path
from functools import wraps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Case, F, Q, When
from django.http import HttpResponse, Http404, JsonResponse, FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from .forms import ArchiveSettingsForm, DivisionForm, SectionForm, TopicForm, BulkTopicsForm, DeleteConfirmationForm, RememberCodeForm
from .models import ArchiveSettings, Bootstrap, Division, Section, Topic
from .ordering import lock_taxonomy, lock_topics, reorder_taxonomy
from research.likes import with_likes, order_by_likes, selected_like_sort


def curator_required(view):
    @wraps(view)
    @login_required
    def wrapped(request, *args, **kwargs):
        if request.user.role != 'CURATOR' or not request.user.is_active:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapped


def configured_archive():
    return get_object_or_404(ArchiveSettings, pk=1)


def public_works(user=None):
    from research.models import Work
    works = Work.objects.filter(status='PUBLISHED', published_version__isnull=False, division__is_deleted=False, published_version__section__is_deleted=False, published_version__section__is_hidden=False, published_version__section__division__is_deleted=False).filter(Q(published_version__topic__isnull=True) | Q(published_version__topic__is_deleted=False)).select_related('division', 'published_version__section', 'published_version__topic')
    return order_by_likes(with_likes(works, user))


@require_GET
def home(request):
    if request.user.is_authenticated and request.user.role in ('STUDENT', 'MODERATOR'):
        from accounts.scope import accessible_divisions
        if accessible_divisions(request.user).count() >= 2:
            return redirect('accounts:choose_division')
    archive = ArchiveSettings.objects.filter(pk=1).first()
    if archive:
        like_sort = selected_like_sort(request)
        works = order_by_likes(public_works(request.user), like_sort)
        return render(request, 'archive/home.html', {'config': archive, 'divisions': Division.objects.filter(is_deleted=False), 'publication_count': works.count(), 'recent_works': works[:15], 'like_sort': like_sort})
    bootstrap = Bootstrap.objects.filter(pk=1).first()
    from accounts.models import User
    registration_available = bool(bootstrap and not bootstrap.closed_at and not User.objects.filter(role='CURATOR').exists())
    return render(request, 'archive/welcome.html', {'registration_available': registration_available})


@require_GET
def favicon(request):
    theme = ArchiveSettings.objects.filter(pk=1).values_list('theme', flat=True).first()
    color = {'forest':'#146b4f', 'blue':'#285eaa', 'burgundy':'#8b3d57', 'letovo':'#143282'}.get(theme, '#146b4f')
    # Only a closed color map is interpolated; no archive/user text enters SVG.
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48" viewBox="0 0 48 48"><rect width="48" height="48" rx="12" fill="' + color + '"/><path d="M13 13h13a7 7 0 0 1 7 7v17H20a7 7 0 0 0-7-3V13Z" fill="#fff"/><path d="M17 18h9m-9 5h10m-10 5h8" stroke="' + color + '" stroke-width="2.5" stroke-linecap="round"/></svg>'
    response = HttpResponse(svg, content_type='image/svg+xml')
    response['Cache-Control'] = 'no-store, max-age=0'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@require_GET
def about(request):
    return redirect('archive:home', permanent=True)


def public_catalog_topics(section_value):
    if not section_value or not section_value.isdecimal() or len(section_value) > 10:
        return Topic.objects.none()
    section_id = int(section_value)
    return Topic.objects.filter(
        section_id=section_id, is_deleted=False, section__is_deleted=False, section__division__is_deleted=False, section__division__uses_topics=True,
        pk__in=public_works().filter(published_version__section_id=section_id).values('published_version__topic_id'),
    ).select_related('section')


@require_GET
def catalog_topics(request):
    configured_archive()
    section_value = request.GET.get('section', '')
    if section_value and (not section_value.isdecimal() or len(section_value) > 10):
        return JsonResponse({'error': 'Некорректный раздел.', 'topics': []}, status=400)
    topics = [
        {'id': topic.pk, 'name': topic.name, 'archived': not (topic.is_active and topic.section.is_active)}
        for topic in public_catalog_topics(section_value)
    ]
    response = JsonResponse({'topics': topics})
    response['Cache-Control'] = 'no-store, max-age=0'
    return response


@require_GET
def catalog(request):
    configured_archive()
    like_sort = selected_like_sort(request)
    works = order_by_likes(public_works(request.user), like_sort)
    q = request.GET.get('q', '').strip()
    error = ''
    if len(q) > 200:
        error = 'Поисковый запрос должен быть не длиннее 200 символов.'
        works = works.none()
        q = q[:200]
    elif q:
        works = works.filter(Q(published_version__title__icontains=q) | Q(published_version__abstract__icontains=q) | Q(published_version__keywords__icontains=q))
    selected = {field: request.GET.get(field, '') for field in ['division', 'section', 'topic', 'kind', 'year']}
    selected['section'] = request.GET.get('category', selected['section'])
    if selected['division']:
        if selected['division'].isdecimal() and len(selected['division']) <= 10:
            works = works.filter(division_id=int(selected['division']))
        else:
            works = works.none()
    category_notice = ''
    if selected['division'] and selected['section']:
        compatible = selected['division'].isdecimal() and len(selected['division']) <= 10 and selected['section'].isdecimal() and len(selected['section']) <= 10
        if compatible:
            compatible = Section.objects.filter(pk=int(selected['section']), division_id=int(selected['division']), is_deleted=False, is_hidden=False, division__is_deleted=False).exists()
        if not compatible:
            selected['section'] = ''
            selected['topic'] = ''
            category_notice = 'Категория и тема сброшены после смены раздела архива. Выберите категорию заново.'
    original_topic = selected['topic']
    topics = public_catalog_topics(selected['section'])
    filter_notice = category_notice
    if original_topic:
        allowed = original_topic.isdecimal() and len(original_topic) <= 10 and topics.filter(pk=int(original_topic)).exists()
        if not allowed:
            selected['topic'] = ''
            filter_notice = 'Фильтр темы сброшен: выбранная тема не соответствует категории или недоступна в каталоге. Уточните тему в дополнительных фильтрах.'
    for field, lookup in [('section', 'published_version__section_id'), ('topic', 'published_version__topic_id')]:
        value = selected[field]
        if value:
            if value.isdecimal() and len(value) <= 10:
                works = works.filter(**{lookup: int(value)})
            else:
                works = works.none()
    if selected['kind']:
        if selected['kind'] in ['RESEARCH', 'MATERIAL', 'PROJECT']:
            works = works.filter(published_version__kind=selected['kind'])
        else:
            works = works.none()
    if selected['year']:
        value = selected['year']
        if len(value) == 4 and value.isdecimal() and 1900 <= int(value) <= timezone.localdate().year:
            works = works.filter(published_version__research_year=int(value))
        else:
            works = works.none()
    all_public = public_works()
    sections = Section.objects.filter(is_deleted=False, division__is_deleted=False, pk__in=all_public.values('published_version__section_id'))
    if selected['division'].isdecimal() and len(selected['division']) <= 10:
        sections = sections.filter(division_id=int(selected['division']))
    divisions = Division.objects.filter(is_deleted=False)
    years = all_public.order_by('-published_version__research_year').values_list('published_version__research_year', flat=True).distinct()
    advanced_open = bool(original_topic) or any(selected[field] for field in ['kind', 'year'])
    page = Paginator(works, 12).get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)
    if not selected['topic']:
        params.pop('topic', None)
    if not selected['section']:
        params.pop('section', None)
        params.pop('category', None)
    return render(request, 'archive/catalog.html', {'page_obj': page, 'q': q, 'selected': selected, 'sections': sections, 'topics': topics, 'years': years, 'filter_query': params.urlencode(), 'search_error': error, 'advanced_open': advanced_open, 'filter_notice': filter_notice, 'divisions': divisions, 'like_sort': like_sort})


@require_GET
def division_detail(request, pk):
    configured_archive()
    division = get_object_or_404(Division, pk=pk, is_deleted=False)
    categories = division.categories.filter(is_deleted=False, is_hidden=False).prefetch_related('topics')
    like_sort = selected_like_sort(request)
    works = order_by_likes(public_works(request.user).filter(division=division), like_sort)
    return render(request, 'archive/division_detail.html', {'division': division, 'current_division': division, 'categories': categories, 'recent_works': works[:6], 'publication_count': works.count(), 'like_sort': like_sort})


@require_GET
def logo(request):
    from .image_validation import MIME_TYPES
    config = configured_archive()
    if not config.logo:
        raise Http404
    extension = Path(config.logo.name).suffix.lower()
    if extension not in MIME_TYPES:
        raise Http404
    try:
        handle = config.logo.open('rb')
    except (OSError, ValueError):
        raise Http404
    response = FileResponse(handle, content_type=MIME_TYPES[extension])
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'no-store, max-age=0'
    return response


@curator_required
@require_GET
def settings_view(request):
    if not ArchiveSettings.objects.filter(pk=1).exists():
        return redirect('archive:organization_settings')
    return render(request, 'archive/settings_choice.html')


@curator_required
@require_http_methods(['GET', 'POST'])
def organization_settings(request):
    instance = ArchiveSettings.objects.filter(pk=1).first()
    form = ArchiveSettingsForm(request.POST or None, request.FILES or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                bootstrap = Bootstrap.objects.select_for_update().get(pk=1)
                if bootstrap.curator_id != request.user.pk or not bootstrap.closed_at:
                    raise PermissionDenied
                locked = ArchiveSettings.objects.select_for_update().filter(pk=1).first()
                locked_form = ArchiveSettingsForm(request.POST, request.FILES, instance=locked)
                if locked_form.is_valid():
                    saved = locked_form.save(commit=False)
                    saved.pk = 1
                    if not saved.registration_code_hash:
                        saved.set_registration_code(secrets.token_urlsafe(18))
                    saved.save()
                else:
                    form = locked_form
        except OSError:
            form.add_error('logo', 'Не удалось сохранить логотип. Повторите загрузку; прежний логотип не изменён.')
        else:
            if locked_form.is_valid():
                messages.success(request, 'Настройки организации сохранены.')
                return redirect('archive:division_settings' if instance is None else 'archive:settings')
    return render(request, 'archive/settings.html', {'form': form, 'is_setup': instance is None})


@curator_required
@require_GET
def division_settings(request):
    configured_archive()
    divisions = list(Division.objects.filter(is_deleted=False))
    return render(request, 'archive/divisions_manage.html', {'divisions': divisions, 'can_add': True, 'expected_division_order': ','.join(str(item.pk) for item in divisions)})


@curator_required
@require_http_methods(['GET', 'POST'])
def division_edit(request, pk=None):
    configured_archive()
    instance = get_object_or_404(Division, pk=pk, is_deleted=False) if pk else None
    form = DivisionForm(request.POST or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                lock_taxonomy()
                current = get_object_or_404(Division.objects.select_for_update(), pk=pk, is_deleted=False) if pk else None
                locked_form = DivisionForm(request.POST, instance=current)
                if locked_form.is_valid():
                    division = locked_form.save(commit=False)
                    if current is None:
                        code = secrets.token_urlsafe(18)
                        division.set_registration_code(code)
                    division.save()
                else:
                    form = locked_form
        except (ValidationError, IntegrityError) as error:
            form.add_error(None, ' '.join(error.messages) if isinstance(error, ValidationError) else 'Не удалось сохранить раздел. Проверьте, не занято ли это название, и повторите попытку.')
        else:
            if locked_form.is_valid():
                if current is None:
                    return code_response(request, division, code)
                messages.success(request, 'Раздел архива сохранён.')
                return redirect('archive:division_settings')
    return render(request, 'archive/division_form.html', {'form': form, 'division': instance})


def code_response(request, division, code, form=None):
    response = render(request, 'archive/code_created.html', {'registration_code': code, 'division': division, 'remember_form': form})
    response['Cache-Control'] = 'private, no-store, max-age=0'
    response['Pragma'] = 'no-cache'
    response['Referrer-Policy'] = 'no-referrer'
    return response


@curator_required
@require_http_methods(['GET', 'POST'])
def division_code(request, pk):
    division = get_object_or_404(Division, pk=pk, is_deleted=False)
    # The first legacy division inherited the archive code hash. Reuse an
    # available encrypted archive code only when that exact hash still matches.
    if not division.encrypted_registration_code:
        config = ArchiveSettings.objects.filter(pk=1).first()
        if config and config.registration_code_hash == division.registration_code_hash:
            old_code = config.get_registration_code()
            if old_code:
                division.remember_registration_code(old_code)
    form = RememberCodeForm(request.POST or None, division=division)
    if request.method == 'POST' and form.is_valid():
        messages.success(request, 'Действующий код сохранён для просмотра. Сам код не изменён.')
        response = redirect('archive:division_code', pk=division.pk)
        response['Cache-Control'] = 'private, no-store, max-age=0'
        return response
    code = division.get_registration_code()
    if not code:
        policy = ArchiveSettings.objects.filter(pk=1).first()
        legacy = policy.get_registration_code() if policy else None
        if legacy and division.check_registration_code(legacy):
            division.remember_registration_code(legacy)
            code = legacy
    return code_response(request, division, code, form=form)


@curator_required
@require_http_methods(['GET', 'POST'])
def division_rotate_code(request, pk):
    if request.method == 'GET':
        return redirect('archive:division_code', pk=pk)
    with transaction.atomic():
        lock_taxonomy()
        division = get_object_or_404(Division.objects.select_for_update(), pk=pk, is_deleted=False)
        code = secrets.token_urlsafe(18)
        division.set_registration_code(code)
        division.save(update_fields=['registration_code_hash', 'encrypted_registration_code'])
    return code_response(request, division, code)


@curator_required
@require_http_methods(['GET', 'POST'])
def rotate_code(request):
    messages.info(request, 'Коды регистрации управляются отдельно для каждого раздела архива.')
    return redirect('archive:division_settings')


def selected_division(request):
    raw = request.GET.get('division') or request.POST.get('division')
    if raw and raw.isdecimal() and len(raw) <= 10:
        return get_object_or_404(Division, pk=int(raw), is_deleted=False)
    return None


@curator_required
@require_GET
def classification(request):
    configured_archive()
    division = selected_division(request)
    if division is None:
        return render(request, 'archive/classification_choice.html', {'divisions': Division.objects.filter(is_deleted=False)})
    sections = list(division.categories.filter(is_deleted=False).prefetch_related('topics').all())
    section_order = ','.join(str(section.pk) for section in sections)
    for section in sections:
        section.visible_topics = [topic for topic in section.topics.all() if not topic.is_deleted]
        section.expected_topic_order = ','.join(str(topic.pk) for topic in section.visible_topics)
    focused_section_id = next((section.pk for section in sections if str(section.pk) == request.GET.get('section')), None)
    return render(request, 'archive/classification.html', {'division': division, 'sections': sections, 'expected_section_order': section_order, 'focused_section_id': focused_section_id})


def classification_redirect(section_id=None, division_id=None):
    if section_id is not None:
        section = Section.objects.get(pk=section_id)
        division_id = section.division_id
    url = reverse('archive:classification')
    if division_id is not None:
        url += f'?division={division_id}'
        if section_id is not None:
            url += f'&section={section_id}#section-{section_id}'
    return redirect(url)


def _taxonomy_edit(request, model, form_class, pk):
    configured_archive()
    query = model.objects.filter(is_deleted=False)
    query = query.filter(division__is_deleted=False) if model is Section else query.filter(section__is_deleted=False, section__division__is_deleted=False, section__division__uses_topics=True)
    instance = get_object_or_404(query, pk=pk) if pk is not None else None
    division = instance.division if model is Section and instance else instance.section.division if instance else selected_division(request)
    form = form_class(request.POST or None, instance=instance, division=division)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                lock_taxonomy()
                if instance:
                    instance = get_object_or_404(query.select_for_update(), pk=pk)
                locked_form = form_class(request.POST, instance=instance, division=division)
                if locked_form.is_valid():
                    saved = locked_form.save()
                    if model is Section and pk is None:
                        for item in locked_form.cleaned_data.get('topics', []):
                            Topic.objects.create(section=saved, **item)
                else:
                    form = locked_form
        except IntegrityError:
            form.add_error(None, 'Такое название уже существует. Ничего не сохранено; обновите страницу и выберите другое.')
        else:
            if locked_form.is_valid():
                messages.success(request, 'Категории и темы сохранены. История существующих работ не изменяется.')
                return classification_redirect(saved.section_id if model is Topic else saved.pk)
    return render(request, 'archive/taxonomy_form.html', {'form': form, 'object': instance, 'division': division, 'entity': 'категорию' if model is Section else 'тему'})


@curator_required
@require_http_methods(['GET', 'POST'])
def section_edit(request, pk=None):
    return _taxonomy_edit(request, Section, SectionForm, pk)


@curator_required
@require_GET
def section_work_titles(request, pk):
    configured_archive()
    section = get_object_or_404(Section, pk=pk, is_deleted=False, division__is_deleted=False)
    from research.models import Work
    draft = Q(status__in=(Work.Status.DRAFT, Work.Status.CHANGES_REQUESTED), draft__isnull=False)
    titles = Work.objects.filter(division=section.division).filter(
        (draft & Q(draft__section=section)) | (~draft & Q(current_version__section=section)),
    ).annotate(export_title=Case(When(draft, then=F('draft__title')), default=F('current_version__title'))).order_by(
        'export_title', 'pk',
    ).values_list('export_title', flat=True)
    lines = [' '.join(title.split()) for title in titles if title and title.strip()]
    response = HttpResponse('\ufeff' + '\n'.join(lines) + ('\n' if lines else ''), content_type='text/plain; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="work-titles-{section.pk}.txt"'
    return response


@curator_required
@require_http_methods(['GET', 'POST'])
def topic_edit(request, pk=None):
    return _taxonomy_edit(request, Topic, TopicForm, pk)


@curator_required
@require_POST
def section_reorder(request, pk):
    return _reorder(request, Section, pk)


@curator_required
@require_POST
def topic_reorder(request, pk):
    return _reorder(request, Topic, pk)


@curator_required
@require_POST
def division_reorder(request, pk):
    return _reorder(request, Division, pk)


def _reorder(request, model, pk):
    configured_archive()
    if model is Division:
        target = get_object_or_404(Division, pk=pk, is_deleted=False)
    elif model is Section:
        target = get_object_or_404(Section, pk=pk, is_deleted=False, division__is_deleted=False)
    else:
        target = get_object_or_404(Topic, pk=pk, is_deleted=False, section__is_deleted=False, section__division__is_deleted=False, section__division__uses_topics=True)
    try:
        reorder_taxonomy(model, pk, request.POST.get('direction'), request.POST.get('expected_order'))
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
    else:
        messages.success(request, 'Порядок сохранён.')
    if model is Division:
        return redirect('archive:division_settings')
    return classification_redirect(target.section_id if model is Topic else None, target.division_id if model is Section else None)


@curator_required
@require_http_methods(['GET', 'POST'])
def bulk_topics(request, pk):
    configured_archive()
    section = get_object_or_404(Section, pk=pk, is_deleted=False, division__is_deleted=False, division__uses_topics=True)
    form = BulkTopicsForm(request.POST or None, section=section)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                lock_taxonomy()
                section = get_object_or_404(Section.objects.select_for_update(), pk=pk, is_deleted=False, division__is_deleted=False)
                lock_topics(section)
                locked_form = BulkTopicsForm(request.POST, section=section)
                if locked_form.is_valid():
                    for item in locked_form.cleaned_data['names']:
                        Topic.objects.create(section=section, **item)
                else:
                    form = locked_form
        except IntegrityError:
            form.add_error('names', 'Одна из тем уже существует. Весь список не сохранён. Проверьте названия.')
        else:
            if locked_form.is_valid():
                messages.success(request, f'Добавлено тем: {len(locked_form.cleaned_data["names"])}.')
                return classification_redirect(section.pk)
    return render(request, 'archive/bulk_topics.html', {'section': section, 'form': form})


def deletion_context(model, obj):
    from research.models import Work
    if model is Division:
        works = Work.objects.filter(division=obj)
        public = public_works().filter(division=obj)
        categories = obj.categories.filter(is_deleted=False).count()
        topics = Topic.objects.filter(section__division=obj, is_deleted=False).count()
    elif model is Section:
        works = Work.objects.filter(Q(versions__section=obj) | Q(draft__section=obj)).distinct()
        public = public_works().filter(published_version__section=obj)
        categories, topics = 0, obj.topics.filter(is_deleted=False).count()
    else:
        works = Work.objects.filter(Q(versions__topic=obj) | Q(draft__topic=obj)).distinct()
        public = public_works().filter(published_version__topic=obj)
        categories = topics = 0
    return {'affected_works': works.count(), 'affected_publications': public.count(), 'affected_categories': categories, 'affected_topics': topics}


@curator_required
@require_http_methods(['GET', 'POST'])
def taxonomy_delete(request, kind, pk):
    configured_archive()
    models = {'division': Division, 'category': Section, 'topic': Topic}
    model = models.get(kind)
    if model is None:
        raise Http404
    obj = get_object_or_404(model, pk=pk, is_deleted=False)
    form = DeleteConfirmationForm(request.POST or None)
    counts = deletion_context(model, obj)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            lock_taxonomy()
            obj = get_object_or_404(model.objects.select_for_update(), pk=pk, is_deleted=False)
            counts = deletion_context(model, obj)
            obj.is_deleted = True
            obj.is_active = False
            obj.save(update_fields=['is_deleted', 'is_active'])
        messages.success(request, f'Удалено: {obj.name}. Публикации скрыты, закрытая история сохранена.')
        if model is Division:
            return redirect('archive:division_settings')
        return classification_redirect(None if model is Section else obj.section_id, obj.division_id if model is Section else None)
    return render(request, 'archive/delete_confirm.html', {'object': obj, 'kind': kind, 'form': form, **counts})
