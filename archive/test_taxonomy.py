import re
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from django.db import IntegrityError, close_old_connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from accounts.models import User
from .models import ArchiveSettings, Bootstrap, Division, Section, Topic


def configure_curator():
    Bootstrap.objects.get_or_create(pk=1)
    curator = User.objects.create_user('taxonomy@example.test', 'Taxonomy-Test-893!', role='CURATOR', full_name='Вымышленный куратор')
    Bootstrap.objects.filter(pk=1).update(curator=curator, closed_at=timezone.now())
    config = ArchiveSettings(name='Тестовый архив', organization='Вымышленная школа', description='Описание', about='Об архиве')
    config.set_registration_code('Private-Code-809!')
    config.save()
    Division.objects.create(name='Основной раздел', description='Описание тестового раздела')
    return curator


def id_snapshot(queryset):
    return ','.join(str(pk) for pk in queryset.values_list('pk', flat=True))


class TaxonomyHTTPTests(TestCase):
    def setUp(self):
        self.curator = configure_curator()
        self.client.force_login(self.curator)

    def assert_positions(self, queryset):
        self.assertEqual(list(queryset.values_list('order', flat=True)), list(range(1, queryset.count() + 1)))

    def test_create_section_with_description_and_multiline_topics_ignores_legacy_order(self):
        first = Section.objects.create(description='Описание для вымышленных тестовых данных', name='Ранее созданный', order=99)
        response = self.client.post(reverse('archive:section_create'), {'division': Division.objects.first().pk, 'name': 'История', 'description': '<script>Описание</script>', 'topics': 'Источники | Тестовое описание темы\n\n Память  города  | Тестовое описание темы\n Культура | Тестовое описание темы', 'order': 1, 'is_active': 'on'})
        self.assertEqual(response.status_code, 302)
        section = Section.objects.get(name='История')
        self.assertEqual(section.order, 2)
        self.assertEqual(list(section.topics.values_list('name', flat=True)), ['Источники', 'Память города', 'Культура'])
        self.assert_positions(Section.objects.all())
        self.assert_positions(section.topics.all())
        page = self.client.get(reverse('archive:section_edit', args=[section.pk]))
        self.assertNotContains(page, 'name="order"')
        self.assertContains(self.client.get(reverse('archive:division_detail', args=[section.division_id])), '&lt;script&gt;Описание&lt;/script&gt;')
        self.client.post(reverse('archive:section_edit', args=[section.pk]), {'division': Division.objects.first().pk, 'name': section.name, 'description': 'Обновлённое описание', 'order': 800, 'is_active': 'on'})
        section.refresh_from_db()
        self.assertEqual(section.order, 2)
        first.refresh_from_db()
        self.assertEqual(first.order, 1)

    def test_section_topics_duplicate_is_all_or_nothing_and_input_is_preserved(self):
        response = self.client.post(reverse('archive:section_create'), {'description': 'Тестовое описание', 'division': Division.objects.first().pk, 'name': 'История', 'topics': 'Память | Тестовое описание темы\n ПАМЯТЬ  | Тестовое описание темы', 'is_active': 'on'})
        self.assertContains(response, 'повторяется')
        self.assertContains(response, 'ПАМЯТЬ')
        self.assertEqual(Section.objects.count(), 0)
        self.assertEqual(Topic.objects.count(), 0)
        with patch('archive.views.Topic.objects.create', side_effect=IntegrityError('simulated race')):
            response = self.client.post(reverse('archive:section_create'), {'description': 'Тестовое описание', 'division': Division.objects.first().pk, 'name': 'История', 'topics': 'Память | Тестовое описание темы\nГород | Тестовое описание темы', 'is_active': 'on'})
        self.assertContains(response, 'Ничего не сохранено')
        self.assertEqual(Section.objects.count(), 0)

    def test_bulk_topics_validate_existing_archived_duplicates_and_append_atomically(self):
        section = Section.objects.create(description='Описание для вымышленных тестовых данных', name='История')
        Topic.objects.create(description='Описание для вымышленных тестовых данных', section=section, name='Память', is_active=False, order=99)
        url = reverse('archive:bulk_topics', args=[section.pk])
        response = self.client.post(url, {'names': 'Новая тема | Тестовое описание темы\nПАМЯТЬ | Тестовое описание темы'})
        self.assertContains(response, 'уже существует')
        self.assertEqual(section.topics.count(), 1)
        response = self.client.post(url, {'names': 'Город | Тестовое описание темы\nДокументы | Тестовое описание темы', 'order': 1})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(section.topics.values_list('name', flat=True)), ['Память', 'Город', 'Документы'])
        self.assert_positions(section.topics.all())
        original_create = Topic.objects.create
        calls = []
        def fail_second(**kwargs):
            calls.append(kwargs)
            if len(calls) == 2:
                raise IntegrityError('simulated race')
            return original_create(**kwargs)
        with patch('archive.views.Topic.objects.create', side_effect=fail_second):
            response = self.client.post(url, {'names': 'Вторая | Тестовое описание темы\nТретья | Тестовое описание темы'})
        self.assertContains(response, 'Весь список не сохранён')
        self.assertEqual(section.topics.count(), 3)

    def test_reorder_sections_and_topics_boundary_stale_and_scope(self):
        a = Section.objects.create(description='Описание для вымышленных тестовых данных', name='Первый')
        b = Section.objects.create(description='Описание для вымышленных тестовых данных', name='Второй')
        c = Section.objects.create(description='Описание для вымышленных тестовых данных', name='Третий')
        expected = id_snapshot(Section.objects.all())
        url = reverse('archive:section_reorder', args=[b.pk])
        self.assertEqual(self.client.post(url, {'direction': 'up', 'expected_order': expected}).status_code, 302)
        self.assertEqual(list(Section.objects.values_list('pk', flat=True)), [b.pk, a.pk, c.pk])
        self.assert_positions(Section.objects.all())
        response = self.client.post(url, {'direction': 'down', 'expected_order': expected}, follow=True)
        self.assertContains(response, 'уже изменён')
        current = id_snapshot(Section.objects.all())
        response = self.client.post(url, {'direction': 'up', 'expected_order': current}, follow=True)
        self.assertContains(response, 'границе списка')
        x = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=a, name='Одна')
        y = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=a, name='Другая')
        z = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=b, name='Чужой раздел')
        snapshot = id_snapshot(a.topics.all())
        self.client.post(reverse('archive:topic_reorder', args=[y.pk]), {'direction': 'up', 'expected_order': snapshot})
        self.assertEqual(list(a.topics.values_list('pk', flat=True)), [y.pk, x.pk])
        self.assertEqual(list(b.topics.values_list('pk', flat=True)), [z.pk])
        self.assert_positions(a.topics.all())
        response = self.client.post(reverse('archive:topic_reorder', args=[z.pk]), {'direction': 'up', 'expected_order': snapshot}, follow=True)
        self.assertContains(response, 'уже изменён')
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertNotContains(self.client.get(reverse('archive:classification'), {'division': Division.objects.first().pk}), 'name="order"')

    def test_topic_lists_collapse_by_default_and_only_known_section_opens(self):
        first = Section.objects.create(description='Описание для вымышленных тестовых данных', name='История')
        second = Section.objects.create(description='Описание для вымышленных тестовых данных', name='Филология')
        a = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=first, name='Источники')
        b = Topic.objects.create(description='Описание для вымышленных тестовых данных', section=first, name='Память', is_active=False)
        Topic.objects.create(description='Описание для вымышленных тестовых данных', section=second, name='Язык')
        url = reverse('archive:classification')
        response = self.client.get(url, {'division': first.division_id})
        attributes = re.findall(r'<details class="section-topics"([^>]*)>', response.content.decode())
        self.assertEqual(len(attributes), 2)
        self.assertTrue(all('open' not in attrs for attrs in attributes))
        self.assertContains(response, 'Темы категории · 2')
        self.assertContains(response, 'Темы категории · 1')
        self.assertEqual(response.context['focused_section_id'], None)
        focused = self.client.get(url, {'division': first.division_id, 'section': first.pk})
        attributes = re.findall(r'<details class="section-topics"([^>]*)>', focused.content.decode())
        self.assertEqual(sum('open' in attrs for attrs in attributes), 1)
        self.assertEqual(focused.context['focused_section_id'], first.pk)
        self.assertContains(focused, f'id="section-{first.pk}"')
        invalid = self.client.get(url, {'division': first.division_id, 'section': '999999999999999999999999999999'})
        self.assertEqual(invalid.context['focused_section_id'], None)
        moved = self.client.post(reverse('archive:topic_reorder', args=[b.pk]), {'direction': 'up', 'expected_order': id_snapshot(first.topics.all())})
        self.assertEqual(moved.url, f'{url}?division={first.division_id}&section={first.pk}#section-{first.pk}')
        appended = self.client.post(reverse('archive:bulk_topics', args=[second.pk]), {'names': 'Текст | Тестовое описание темы'})
        self.assertEqual(appended.url, f'{url}?division={second.division_id}&section={second.pk}#section-{second.pk}')
        created = self.client.post(reverse('archive:section_create'), {'description': 'Тестовое описание', 'division': Division.objects.first().pk, 'name': 'Общество', 'topics': 'Политика | Тестовое описание темы\nПраво | Тестовое описание темы', 'is_active': 'on'})
        section = Section.objects.get(name='Общество')
        self.assertEqual(created.url, f'{url}?division={section.division_id}&section={section.pk}#section-{section.pk}')
        self.assertEqual(section.topics.count(), 2)

    def test_reorder_enforces_curator_and_csrf_and_deferrable_uniqueness(self):
        first = Section.objects.create(description='Описание для вымышленных тестовых данных', name='Первый')
        second = Section.objects.create(description='Описание для вымышленных тестовых данных', name='Второй')
        student = User.objects.create_user('pupil@example.test', 'Test-Pupil-123!', full_name='Ученик')
        self.client.force_login(student)
        url = reverse('archive:section_reorder', args=[second.pk])
        self.assertEqual(self.client.post(url, {'direction': 'up', 'expected_order': id_snapshot(Section.objects.all())}).status_code, 403)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.curator)
        self.assertEqual(csrf.post(url, {'direction': 'up', 'expected_order': id_snapshot(Section.objects.all())}).status_code, 403)
        # SET CONSTRAINTS forces a commit-time check inside TestCase's transaction.
        with self.assertRaises(IntegrityError), transaction.atomic():
            Section.objects.filter(pk=second.pk).update(order=first.order)
            with connection.cursor() as cursor:
                cursor.execute('SET CONSTRAINTS unique_section_position IMMEDIATE')


class TaxonomyConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.curator = configure_curator()

    def clients(self):
        clients = [Client(), Client()]
        for client in clients:
            client.force_login(self.curator)
        return clients

    def test_concurrent_append_has_unique_contiguous_positions(self):
        barrier = Barrier(2)
        clients = self.clients()
        def append(index):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return clients[index].post(reverse('archive:section_create'), {'description': 'Тестовое описание', 'division': Division.objects.first().pk, 'name': f'Раздел {index}', 'topics': f'Тема {index} | Описание первой темы\nОбщая | Описание общей темы', 'is_active': 'on'}).status_code
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(append, [0, 1])), [302, 302])
        self.assertEqual(list(Section.objects.values_list('order', flat=True)), [1, 2])
        for section in Section.objects.all():
            self.assertEqual(list(section.topics.values_list('order', flat=True)), [1, 2])

    def test_concurrent_reorder_same_snapshot_accepts_one_change(self):
        items = [Section.objects.create(description='Описание для вымышленных тестовых данных', name=f'Раздел {number}') for number in range(3)]
        expected = id_snapshot(Section.objects.all())
        barrier = Barrier(2)
        clients = self.clients()
        def reorder(index):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return clients[index].post(reverse('archive:section_reorder', args=[items[1].pk]), {'direction': 'up' if index == 0 else 'down', 'expected_order': expected}, follow=True).content.decode()
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(reorder, [0, 1]))
        self.assertEqual(sum('Порядок сохранён.' in response for response in responses), 1)
        self.assertEqual(sum('уже изменён' in response for response in responses), 1)
        self.assertEqual(list(Section.objects.values_list('order', flat=True)), [1, 2, 3])


class TaxonomyMigrationTests(TransactionTestCase):
    migrate_from = ('archive', '0002_bootstrap_guard')
    migrate_to = ('archive', '0003_alter_section_options_alter_topic_options_and_more')

    def test_v1_gapped_and_duplicate_orders_become_stable_unique_positions(self):
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])
        try:
            old = executor.loader.project_state([self.migrate_from]).apps
            OldArchive = old.get_model('archive', 'ArchiveSettings')
            OldArchive.objects.create(pk=1, name='Старый архив', description='Описание прежнего архива', organization='Школа', about='Об архиве', registration_code_hash='legacy-hash')
            OldSection = old.get_model('archive', 'Section')
            OldTopic = old.get_model('archive', 'Topic')
            a = OldSection.objects.create(name='Первый', normalized_name='первый', order=0)
            b = OldSection.objects.create(name='Второй', normalized_name='второй', order=0)
            c = OldSection.objects.create(name='Третий', normalized_name='третий', order=40)
            x = OldTopic.objects.create(section_id=a.pk, name='Тема первая', normalized_name='тема первая', order=50)
            y = OldTopic.objects.create(section_id=a.pk, name='Тема вторая', normalized_name='тема вторая', order=0)
            z = OldTopic.objects.create(section_id=a.pk, name='Тема третья', normalized_name='тема третья', order=50)
            executor = MigrationExecutor(connection)
            executor.migrate([self.migrate_to])
            self.assertEqual(list(Section.objects.values_list('pk', 'order')), [(a.pk, 1), (b.pk, 2), (c.pk, 3)])
            self.assertEqual(list(Topic.objects.values_list('pk', 'order')), [(y.pk, 1), (x.pk, 2), (z.pk, 3)])
            self.assertEqual(Section.objects.filter(pk=a.pk).values_list('description', flat=True).get(), '')
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
