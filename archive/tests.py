import re
from django.contrib.auth import get_user_model
from django.db import DatabaseError, IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from .models import ArchiveSettings, Bootstrap, Division, Section, Topic

User = get_user_model()


class ArchiveTests(TestCase):
    def curator(self):
        user = User.objects.create_user(email='curator@example.test', password='PrivatePassword-872!', full_name='Закрытое имя куратора', role='CURATOR')
        Bootstrap.objects.filter(pk=1).update(curator=user, closed_at=timezone.now())
        return user

    def config(self):
        config = ArchiveSettings(name='Архив исследований', description='Описание архива', organization='Вымышленная школа', about='Материалы опубликованы с разрешения.', theme='forest')
        config.set_registration_code('PrivateRegistrationCode-487')
        config.save()
        Division.objects.create(name='Основной раздел', description='Описание тестового раздела')
        return config

    def public_work(self, owner, section, title='История города', abstract='Исследование городских пространств', keywords='история, City', topic=None, research_year=None):
        from research.models import Work, WorkVersion
        work = Work.objects.create(owner=owner, division=section.division)
        version = WorkVersion.objects.create(work=work, number=1, title=title, abstract=abstract, keywords=keywords, section=section, topic=topic, main_file='documents/example.pdf', original_name='Исследование.pdf', mime_type='application/pdf', research_year=research_year or timezone.localdate().year)
        work.current_version = version
        work.published_version = version
        work.status = 'PUBLISHED'
        work.published_at = timezone.now()
        work.save()
        return work

    def test_clean_install_home_and_private_catalog(self):
        response = self.client.get(reverse('archive:home'))
        self.assertContains(response, 'Создать архив')
        self.assertEqual(self.client.get(reverse('archive:catalog')).status_code, 404)
        self.assertRedirects(self.client.get(reverse('archive:about')), reverse('archive:home'), status_code=301)
        self.assertEqual(self.client.get(reverse('archive:catalog_topics'), {'section': 1}).status_code, 404)
        self.assertFalse(ArchiveSettings.objects.exists())
        self.assertEqual(User.objects.count(), 0)

    def test_waiting_home_after_registration_without_settings(self):
        curator = self.curator()
        response = self.client.get(reverse('archive:home'))
        self.assertContains(response, 'Архив готовится к открытию')
        self.assertNotContains(response, 'href="/accounts/curator/register/"')
        self.assertEqual(self.client.get(reverse('accounts:curator_register')).status_code, 404)
        self.client.force_login(curator)
        self.assertRedirects(self.client.get(reverse('archive:settings')), reverse('archive:organization_settings'))

    def test_bootstrap_closure_cannot_be_reset_or_deleted(self):
        self.curator()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Bootstrap.objects.filter(pk=1).update(closed_at=None, curator=None)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Bootstrap.objects.filter(pk=1).delete()
        self.assertIsNotNone(Bootstrap.objects.get(pk=1).closed_at)

    def test_settings_singleton_constraint(self):
        self.config()
        with self.assertRaises(IntegrityError), transaction.atomic():
            ArchiveSettings.objects.create(pk=2, name='Второй')

    def test_settings_setup_hashes_code_and_rotates_once(self):
        self.client.force_login(self.curator())
        data = {'name': 'Архив <script>alert(1)</script>', 'description': 'Описание', 'organization': 'Школа', 'about': 'Открытые исследования', 'theme': 'blue', 'registration_open': 'on'}
        self.assertRedirects(self.client.post(reverse('archive:organization_settings'), data), reverse('archive:division_settings'))
        self.assertFalse(Division.objects.exists())
        response = self.client.post(reverse('archive:division_create'), {'name': 'Гуманитарные науки', 'description': 'Исследования человека и общества', 'is_active': 'on', 'registration_open': 'on'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        code = response.context['registration_code']
        division = Division.objects.get()
        self.assertTrue(division.check_registration_code(code))
        self.assertNotEqual(division.registration_code_hash, code)
        self.assertNotIn(code, str(dict(self.client.session)))
        response = self.client.post(reverse('archive:division_rotate_code', args=[division.pk]))
        division.refresh_from_db()
        self.assertFalse(division.check_registration_code(code))
        self.assertTrue(division.check_registration_code(response.context['registration_code']))
        self.assertEqual(self.client.get(reverse('archive:division_rotate_code', args=[division.pk])).status_code, 302)
        page = self.client.get(reverse('archive:home'))
        self.assertContains(page, '&lt;script&gt;')
        self.assertNotContains(page, '<script>alert(1)</script>')

    def test_setup_requires_curator_and_csrf(self):
        self.config()
        student = User.objects.create_user(email='student@example.test', password='Password-729!', full_name='Ученик', role='STUDENT')
        self.client.force_login(student)
        self.assertEqual(self.client.get(reverse('archive:settings')).status_code, 403)
        self.assertEqual(self.client.post(reverse('archive:rotate_code')).status_code, 403)
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.curator())
        self.assertEqual(secure.post(reverse('archive:rotate_code')).status_code, 403)

    def test_taxonomy_names_are_normalized_and_scoped(self):
        self.client.force_login(self.curator())
        self.config()
        first = self.client.post(reverse('archive:section_create'), {'description': 'Тестовое описание', 'division': Division.objects.first().pk, 'name': ' История  города ', 'order': 1, 'is_active': 'on'})
        self.assertEqual(first.status_code, 302)
        section = Section.objects.get()
        self.assertEqual(section.name, 'История города')
        duplicate = self.client.post(reverse('archive:section_create'), {'description': 'Тестовое описание', 'division': Division.objects.first().pk, 'name': 'ИСТОРИЯ ГОРОДА', 'order': 2, 'is_active': 'on'})
        self.assertContains(duplicate, 'уже существует')
        self.assertEqual(Section.objects.count(), 1)
        Topic.objects.create(description='Описание для вымышленных тестовых данных', section=section, name='Память')
        duplicate = self.client.post(reverse('archive:topic_create'), {'description': 'Тестовое описание', 'division': Division.objects.first().pk, 'section': section.pk, 'name': ' ПАМЯТЬ ', 'order': 0, 'is_active': 'on'})
        self.assertContains(duplicate, 'уже существует')
        other = Section.objects.create(description='Описание для вымышленных тестовых данных', name='Общество')
        Topic.objects.create(description='Описание для вымышленных тестовых данных', section=other, name='Память')
        self.assertEqual(Topic.objects.count(), 2)

    def test_existing_topic_cannot_be_moved_between_sections(self):
        self.client.force_login(self.curator())
        self.config()
        original = Section.objects.create(description='Описание для вымышленных тестовых данных', name='История')
        other = Section.objects.create(description='Описание для вымышленных тестовых данных', name='Филология')
        topic = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=original, name='Источники')
        response = self.client.post(reverse('archive:topic_edit', args=[topic.pk]), {'description': 'Тестовое описание', 'division': Division.objects.first().pk, 'section': other.pk, 'name': 'Обновлённые источники', 'order': 1, 'is_active': 'on'})
        self.assertEqual(response.status_code, 302)
        topic.refresh_from_db()
        self.assertEqual(topic.section_id, original.pk)
        self.assertEqual(topic.name, 'Обновлённые источники')

    def test_public_catalog_search_filters_and_archived_classification(self):
        owner = self.curator()
        self.config()
        section = Section.objects.create(description='Описание для вымышленных тестовых данных', name='История')
        topic = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=section, name='Память города')
        public = self.public_work(owner, section, topic=topic)
        from research.models import Work, WorkDraft
        hidden = Work.objects.create(owner=owner)
        WorkDraft.objects.create(work=hidden, title='Закрытая работа')
        catalog_url = reverse('archive:catalog')
        for query in [{'q': 'ИСТОРИЯ'}, {'q': 'city'}, {'q': 'ГОРОДСКИХ'}, {'section': section.pk, 'topic': topic.pk, 'kind': 'RESEARCH', 'year': public.published_at.year}]:
            response = self.client.get(catalog_url, query)
            self.assertContains(response, 'История города')
            self.assertEqual(response.context['page_obj'].paginator.count, 1)
            self.assertNotContains(response, 'Закрытая работа')
            self.assertNotContains(response, owner.email)
            self.assertNotContains(response, owner.full_name)
        section.is_active = False
        section.save()
        response = self.client.get(catalog_url, {'section': section.pk})
        self.assertContains(response, 'История города')
        self.assertContains(response, '(архив)')
        self.assertEqual(self.client.get(catalog_url, {'section': 'broken'}).context['page_obj'].paginator.count, 0)
        self.assertEqual(self.client.get(catalog_url, {'year': '99999999'}).context['page_obj'].paginator.count, 0)
        mismatch = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=Section.objects.create(description='Описание для вымышленных тестовых данных', name='Иной раздел'), name='Другая тема')
        incompatible = self.client.get(catalog_url, {'section': section.pk, 'topic': mismatch.pk})
        self.assertEqual(incompatible.context['page_obj'].paginator.count, 1)
        self.assertEqual(incompatible.context['selected']['topic'], '')
        self.assertContains(incompatible, 'Фильтр темы сброшен')
        public.status = 'WITHDRAWN'
        public.save()
        self.assertEqual(self.client.get(catalog_url).context['page_obj'].paginator.count, 0)

    def test_catalog_year_means_research_year_and_topics_follow_selected_section(self):
        owner = self.curator()
        self.config()
        first = Section.objects.create(description='Описание для вымышленных тестовых данных', name='История')
        second = Section.objects.create(description='Описание для вымышленных тестовых данных', name='Филология')
        local_topic = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=first, name='Источники')
        other_topic = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=second, name='Язык')
        research_year = timezone.localdate().year - 3
        self.public_work(owner, first, title='Работа прежнего года', topic=local_topic, research_year=research_year)
        self.public_work(owner, second, title='Другая работа', topic=other_topic)
        url = reverse('archive:catalog')
        response = self.client.get(url, {'year': research_year, 'section': first.pk})
        self.assertEqual(response.context['page_obj'].paginator.count, 1)
        self.assertContains(response, 'Работа прежнего года')
        self.assertEqual(list(response.context['topics']), [local_topic])
        self.assertTrue(response.context['advanced_open'])
        self.assertContains(response, 'Дополнительные фильтры')
        self.assertContains(response, f'Год работы: {research_year}')
        current_publication_year = self.client.get(url, {'year': timezone.localdate().year, 'section': first.pk})
        self.assertEqual(current_publication_year.context['page_obj'].paginator.count, 0)
        default = self.client.get(url)
        self.assertEqual(list(default.context['topics']), [])
        self.assertFalse(default.context['advanced_open'])

    def test_public_topic_endpoint_only_exposes_matching_published_topics(self):
        owner = self.curator()
        self.config()
        section = Section.objects.create(description='Описание для вымышленных тестовых данных', name='История')
        other = Section.objects.create(description='Описание для вымышленных тестовых данных', name='Филология')
        published_topic = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=section, name='Память')
        archived_topic = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=section, name='Источники', is_active=False)
        hidden_topic = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=section, name='Закрытая тема')
        other_topic = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=other, name='Язык')
        self.public_work(owner, section, topic=published_topic)
        self.public_work(owner, section, topic=archived_topic)
        self.public_work(owner, other, topic=other_topic)
        withdrawn = self.public_work(owner, section, topic=hidden_topic)
        withdrawn.status = 'WITHDRAWN'
        withdrawn.save()
        url = reverse('archive:catalog_topics')
        response = self.client.get(url, {'section': section.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'topics': [
            {'id': published_topic.pk, 'name': 'Память', 'archived': False},
            {'id': archived_topic.pk, 'name': 'Источники', 'archived': True},
        ]})
        self.assertNotContains(response, hidden_topic.name)
        self.assertNotContains(response, other_topic.name)
        self.assertNotContains(response, owner.email)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(self.client.get(url).json(), {'topics': []})
        self.assertEqual(self.client.get(url, {'section': '999999'}).json(), {'topics': []})
        self.assertEqual(self.client.get(url, {'section': 'broken'}).status_code, 400)
        self.assertEqual(self.client.get(url, {'section': '9' * 50}).status_code, 400)
        self.assertEqual(self.client.post(url, {'section': section.pk}).status_code, 405)
        section.is_active = False
        section.save()
        archived_section = self.client.get(url, {'section': section.pk}).json()['topics']
        self.assertTrue(all(topic['archived'] for topic in archived_section))

    def test_no_javascript_stale_topic_clears_with_explanation_and_preserves_other_filters(self):
        owner = self.curator()
        self.config()
        first = Section.objects.create(description='Описание для вымышленных тестовых данных', name='История')
        second = Section.objects.create(description='Описание для вымышленных тестовых данных', name='Филология')
        old_topic = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=first, name='Память')
        new_topic = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=second, name='Язык')
        self.public_work(owner, first, title='Общее исследование', topic=old_topic)
        self.public_work(owner, second, title='Общее исследование нового раздела', topic=new_topic)
        response = self.client.get(reverse('archive:catalog'), {'section': second.pk, 'topic': old_topic.pk, 'q': 'Общее', 'kind': 'RESEARCH', 'year': timezone.localdate().year})
        self.assertContains(response, 'Фильтр темы сброшен')
        self.assertEqual(response.context['selected']['topic'], '')
        self.assertEqual(response.context['selected']['section'], str(second.pk))
        self.assertEqual(response.context['selected']['kind'], 'RESEARCH')
        self.assertEqual(response.context['q'], 'Общее')
        self.assertEqual(response.context['page_obj'].paginator.count, 1)
        self.assertNotIn('topic=', response.context['filter_query'])
        self.assertEqual(list(response.context['topics']), [new_topic])
        self.assertContains(response, 'catalog-filters.js')
        self.assertContains(response, 'data-topics-url=')

    def test_catalog_paginates_and_keeps_filters(self):
        owner = self.curator()
        self.config()
        section = Section.objects.create(description='Описание для вымышленных тестовых данных', name='Гуманитарные науки')
        for number in range(13):
            self.public_work(owner, section, title=f'Память {number}')
        response = self.client.get(reverse('archive:catalog'), {'q': 'Память', 'kind': 'RESEARCH'})
        self.assertEqual(response.context['page_obj'].paginator.count, 13)
        self.assertEqual(len(response.context['page_obj']), 12)
        self.assertContains(response, 'kind=RESEARCH')
        self.assertContains(response, 'page=2')
        next_page = self.client.get(reverse('archive:catalog'), {'q': 'Память', 'page': 2})
        self.assertEqual(len(next_page.context['page_obj']), 1)
        self.assertEqual(self.client.get(reverse('archive:catalog'), {'page': 'broken'}).status_code, 200)
        too_long = self.client.get(reverse('archive:catalog'), {'q': 'x' * 201})
        self.assertContains(too_long, 'не длиннее 200')
