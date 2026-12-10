import io
import re
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from threading import Barrier
from PIL import Image
from django.contrib.auth.hashers import make_password
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction, close_old_connections
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from accounts.models import User
from research.models import Work, WorkVersion
from research.test_files import document_bytes
from .models import ArchiveSettings, Bootstrap, Division, Section, Topic, default_division_id
from .views import public_works


def configure():
    Bootstrap.objects.get_or_create(pk=1)
    curator = User.objects.create_user('hierarchy@example.test', 'Hierarchy-Test-729!', role='CURATOR', full_name='Вымышленный куратор')
    Bootstrap.objects.filter(pk=1).update(curator=curator, closed_at=timezone.now())
    config = ArchiveSettings.objects.create(pk=1, name='Тестовый архив', description='Описание архива', organization='Вымышленная школа', about='Об организации')
    return curator, config


class HierarchyHTTPTests(TestCase):
    def setUp(self):
        self.curator, self.config = configure()
        self.client.force_login(self.curator)
        self.media = TemporaryDirectory()
        setting = override_settings(MEDIA_ROOT=self.media.name)
        setting.enable()
        self.addCleanup(setting.disable)
        self.addCleanup(self.media.cleanup)

    def division(self, name='Гуманитарные науки'):
        return Division.objects.create(name=name, description='Изучаем человека и общество')

    def category(self, division, name='История'):
        return Section.objects.create(division=division, name=name, description='Изучение прошлого')

    def published(self, division, category, topic=None):
        work = Work.objects.create(owner=self.curator, division=division)
        version = WorkVersion.objects.create(work=work, number=1, title='Вымышленное исследование', abstract='Описание исследования', section=category, topic=topic, research_year=timezone.localdate().year, main_file=SimpleUploadedFile('example.pdf', document_bytes('.pdf')), original_name='example.pdf', mime_type='application/pdf')
        work.current_version = work.published_version = version
        work.status = 'PUBLISHED'
        work.published_at = timezone.now()
        work.save()
        return work

    def test_settings_choices_and_fresh_organization_have_no_phantom_division(self):
        self.assertIsNone(default_division_id())
        response = self.client.get(reverse('archive:settings'))
        self.assertContains(response, reverse('archive:organization_settings'))
        self.assertContains(response, reverse('archive:division_settings'))
        response = self.client.get(reverse('archive:classification'))
        self.assertContains(response, 'Выберите раздел архива')
        self.assertEqual(Division.objects.count(), 0)

    def test_unlimited_divisions_keep_codes_and_deleted_division_history(self):
        url = reverse('archive:division_create')
        for number in range(7):
            response = self.client.post(url, {'name': f'Раздел {number}', 'description': 'Обязательное описание', 'is_active': 'on', 'registration_open': 'on'})
            self.assertEqual(response.status_code, 200)
            division = Division.objects.get(name=f'Раздел {number}')
            code = response.context['registration_code']
            self.assertTrue(division.check_registration_code(code))
            self.assertNotEqual(division.registration_code_hash, code)
        self.assertEqual(Division.objects.filter(is_deleted=False).count(), 7)
        retired = Division.objects.first()
        self.client.post(reverse('archive:division_delete', args=[retired.pk]), {'confirm': 'on'})
        retired.refresh_from_db()
        self.assertTrue(retired.is_deleted)
        self.assertFalse(retired.is_active)
        response = self.client.post(url, {'name': retired.name, 'description': 'Ещё одно описание', 'is_active': 'on'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Division.objects.filter(is_deleted=False).count(), 7)
        self.assertEqual(Division.objects.count(), 8)
        self.assertEqual(Division.objects.filter(is_deleted=False).get(name=retired.name).order, 8)

    def test_required_descriptions_and_bulk_are_all_or_nothing(self):
        self.assertContains(self.client.post(reverse('archive:division_create'), {'name': 'Пустой', 'description': '  '}), 'Обязательное поле')
        self.assertFalse(Division.objects.exists())
        division = self.division()
        payload = {'division': division.pk, 'name': 'История', 'description': 'Описание категории', 'topics': 'Память | Корректное описание\nГород', 'is_active': 'on'}
        self.assertContains(self.client.post(reverse('archive:section_create'), payload), 'название и описание')
        self.assertFalse(Section.objects.exists())
        payload['topics'] = 'Память | Изучение памяти\nГород | Городская история'
        self.assertEqual(self.client.post(reverse('archive:section_create'), payload).status_code, 302)
        category = Section.objects.get()
        self.assertEqual(list(category.topics.values_list('description', flat=True)), ['Изучение памяти', 'Городская история'])
        self.assertContains(self.client.post(reverse('archive:bulk_topics', args=[category.pk]), {'names': 'Культура | Новая тема\nПАМЯТЬ | Дубликат'}), 'уже существует')
        self.assertEqual(category.topics.count(), 2)
        for model, kwargs in [(Division, {'name': 'Без описания'}), (Section, {'division': division, 'name': 'Без описания'}), (Topic, {'section': category, 'name': 'Без описания'})]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.create(description='  \n ', **kwargs)

    def test_category_names_and_order_are_scoped_to_division(self):
        first, second = self.division(), self.division('Естественные науки')
        a, b = self.category(first), self.category(second)
        c = self.category(first, 'Обществознание')
        self.assertEqual((a.order, b.order, c.order), (1, 1, 2))
        response = self.client.get(reverse('archive:classification'), {'division': first.pk})
        self.assertEqual([item.pk for item in response.context['sections']], [a.pk, c.pk])
        self.client.post(reverse('archive:section_reorder', args=[c.pk]), {'direction': 'up', 'expected_order': f'{a.pk},{c.pk}'})
        self.assertEqual(list(first.categories.values_list('pk', flat=True)), [c.pk, a.pk])
        self.assertEqual(list(second.categories.values_list('pk', flat=True)), [b.pk])
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.category(first)

    def test_delete_confirmation_hides_publication_but_keeps_history_and_file(self):
        division = self.division()
        category = self.category(division)
        topic = Topic.objects.create(section=category, name='Память', description='Источники памяти')
        work = self.published(division, category, topic)
        url = reverse('archive:topic_delete', args=[topic.pk])
        response = self.client.get(url)
        self.assertEqual(response.context['affected_publications'], 1)
        self.assertEqual(response.context['affected_works'], 1)
        self.assertFalse(Topic.objects.get(pk=topic.pk).is_deleted)
        self.assertEqual(self.client.post(url, {}).status_code, 200)
        self.assertFalse(Topic.objects.get(pk=topic.pk).is_deleted)
        self.assertEqual(self.client.post(url, {'confirm': 'on'}).status_code, 302)
        work.refresh_from_db()
        self.assertEqual(work.status, 'PUBLISHED')
        self.assertTrue(work.published_version.main_file.storage.exists(work.published_version.main_file.name))
        self.assertEqual(public_works().count(), 0)
        self.assertEqual(self.client.get(reverse('research:public_detail', args=[work.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('research:public_download', args=[work.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('archive:catalog_topics'), {'section': category.pk}).json(), {'topics': []})
        self.assertEqual(WorkVersion.objects.filter(work=work).count(), 1)

    def test_category_and_division_deletion_hide_descendant_public_materials(self):
        division = self.division()
        first, second = self.category(division), self.category(division, 'Филология')
        a, b = self.published(division, first), self.published(division, second)
        self.client.post(reverse('archive:section_delete', args=[first.pk]), {'confirm': 'on'})
        self.assertEqual(list(public_works().values_list('pk', flat=True)), [b.pk])
        self.client.post(reverse('archive:division_delete', args=[division.pk]), {'confirm': 'on'})
        self.assertFalse(public_works().exists())
        self.assertEqual(self.client.get(reverse('archive:division_detail', args=[division.pk])).status_code, 404)
        self.assertEqual(Work.objects.count(), 2)
        self.assertEqual(Section.objects.count(), 2)
        self.assertEqual(self.client.get(reverse('archive:home')).context['divisions'].count(), 0)

    def test_logo_public_route_validates_actual_content_and_bad_replace_preserves_previous(self):
        self.assertEqual(self.client.get(reverse('archive:logo')).status_code, 404)
        data = {'name': self.config.name, 'description': self.config.description, 'organization': self.config.organization, 'about': self.config.about, 'theme': 'blue'}
        pixels = io.BytesIO(); Image.new('RGB', (30, 20), 'blue').save(pixels, format='PNG')
        data['logo'] = SimpleUploadedFile('school.PNG', pixels.getvalue(), content_type='application/octet-stream')
        self.assertEqual(self.client.post(reverse('archive:organization_settings'), data).status_code, 302)
        self.config.refresh_from_db(); previous = self.config.logo.name
        response = self.client.get(reverse('archive:logo'))
        self.assertEqual(response['Content-Type'], 'image/png')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(b''.join(response.streaming_content), pixels.getvalue())
        data['logo'] = SimpleUploadedFile('script.svg', b'<svg onload="alert(1)"/>', content_type='image/svg+xml')
        self.assertEqual(self.client.post(reverse('archive:organization_settings'), data).status_code, 200)
        self.config.refresh_from_db()
        self.assertEqual(self.config.logo.name, previous)


class DivisionConcurrencyTests(TransactionTestCase):
    def test_concurrent_creators_keep_unique_positions_after_fifth_division(self):
        curator, _ = configure()
        for number in range(6):
            Division.objects.create(name=f'Раздел {number}', description='Обязательное описание')
        clients = [Client(), Client()]
        for client in clients: client.force_login(curator)
        barrier = Barrier(2)
        def create(index):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return clients[index].post(reverse('archive:division_create'), {'name': f'Конкурент {index}', 'description': 'Описание', 'is_active': 'on'}).content.decode()
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(create, [0, 1]))
        self.assertEqual(Division.objects.filter(is_deleted=False).count(), 8)
        self.assertEqual(list(Division.objects.values_list('order', flat=True)), list(range(1, 9)))
        for index, response in enumerate(responses):
            code = re.search(r'<code class="registration-code">([^<]+)</code>', response)
            self.assertIsNotNone(code)
            division = Division.objects.get(name=f'Конкурент {index}')
            self.assertTrue(division.check_registration_code(code.group(1)))
            self.assertEqual(division.get_registration_code(), code.group(1))


class HierarchyMigrationTests(TransactionTestCase):
    def migrate_old(self):
        executor = MigrationExecutor(connection)
        executor.migrate([('archive', '0003_alter_section_options_alter_topic_options_and_more')])
        return executor.loader.project_state([('archive', '0003_alter_section_options_alter_topic_options_and_more')]).apps

    def restore_latest(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_empty_install_migration_creates_no_division(self):
        self.migrate_old()
        try:
            executor = MigrationExecutor(connection); executor.migrate([('archive', '0004_division_hierarchy')])
            model = executor.loader.project_state([('archive', '0004_division_hierarchy')]).apps.get_model('archive', 'Division')
            self.assertEqual(model.objects.count(), 0)
        finally:
            self.restore_latest()

    def test_old_catalog_and_hash_are_moved_to_one_division_and_descriptions_backfilled(self):
        old = self.migrate_old()
        try:
            Archive = old.get_model('archive', 'ArchiveSettings'); Category = old.get_model('archive', 'Section'); OldTopic = old.get_model('archive', 'Topic')
            old_hash = make_password('Old-Archive-Code-739!')
            Archive.objects.create(pk=1, name='Старый архив', description='Описание прежнего архива', organization='Школа', about='Сведения', registration_code_hash=old_hash)
            category = Category.objects.create(name='История', normalized_name='история', description='', order=1)
            topic = OldTopic.objects.create(section_id=category.pk, name='Память', normalized_name='память', order=1)
            executor = MigrationExecutor(connection); executor.migrate([('archive', '0004_division_hierarchy')])
            new = executor.loader.project_state([('archive', '0004_division_hierarchy')]).apps
            division = new.get_model('archive', 'Division').objects.get()
            self.assertEqual(division.name, 'Основной раздел')
            self.assertEqual(division.registration_code_hash, old_hash)
            saved_category = new.get_model('archive', 'Section').objects.get(pk=category.pk)
            saved_topic = new.get_model('archive', 'Topic').objects.get(pk=topic.pk)
            self.assertEqual(saved_category.division_id, division.pk)
            self.assertTrue(saved_category.description.strip())
            self.assertTrue(saved_topic.description.strip())
        finally:
            self.restore_latest()
