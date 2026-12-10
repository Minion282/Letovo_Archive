"""Unlimited sections retain taxonomy invariants, permissions and safe upgrades."""
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from accounts.models import User
from .models import Division
from .test_hierarchy import configure


class UnlimitedDivisionV186Tests(TestCase):
    def setUp(self):
        self.curator, _ = configure()
        self.client.force_login(self.curator)

    def create_divisions(self, count=12):
        return [Division.objects.create(name=f'Направление {index}', description=f'Описание направления {index}') for index in range(1, count + 1)]

    def test_all_divisions_are_rendered_in_both_menus_and_add_stays_available(self):
        divisions = self.create_divisions()
        response = self.client.get(reverse('archive:division_settings'))
        self.assertTrue(response.context['can_add'])
        self.assertContains(response, reverse('archive:division_create'))
        self.assertNotContains(response, 'Созданы все пять разделов')
        header = response.content.decode().split('<header class="site-header">', 1)[1].split('</header>', 1)[0]
        for division in divisions:
            href = f'href="{reverse("archive:division_detail", args=[division.pk])}"'
            self.assertEqual(header.count(href), 2)
        self.assertIn('header-account-actions', header)
        self.assertIn('mobile-account-actions', header)
        self.assertContains(response, 'division-navigation.css')
        self.assertContains(response, 'division-navigation.js')

    def test_current_last_division_is_marked_in_both_lists_for_guest(self):
        last = self.create_divisions()[-1]
        self.client.logout()
        response = self.client.get(reverse('archive:division_detail', args=[last.pk]))
        header = response.content.decode().split('<header class="site-header">', 1)[1].split('</header>', 1)[0]
        self.assertEqual(header.count('aria-current="page"'), 2)
        self.assertEqual(header.count(f'href="{reverse("archive:division_detail", args=[last.pk])}" aria-current="page"'), 2)

    def test_bulk_and_raw_sql_inserts_allow_more_than_five(self):
        self.create_divisions(6)
        Division.objects.bulk_create([Division(name='Пакетный раздел', normalized_name='пакетный раздел', description='Описание пакетного раздела', order=7)])
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO archive_division
                    (name, normalized_name, description, "order", is_active,
                     is_deleted, registration_code_hash, allow_card_images,
                     registration_open, uses_topics, encrypted_registration_code)
                VALUES (%s, %s, %s, %s, true, false, '', true, true, true, '')
            """, ['Раздел через SQL', 'раздел через sql', 'Описание раздела через SQL', 8])
        self.assertEqual(Division.objects.filter(is_deleted=False).count(), 8)
        # Restoring an archived division also has no count limit.
        Division.objects.filter(order=1).update(is_deleted=True)
        Division.objects.filter(order=1).update(is_deleted=False)
        self.assertEqual(Division.objects.filter(is_deleted=False).count(), 8)
        next_division = Division.objects.create(name='Следующий раздел', description='Порядок после пакетной вставки')
        self.assertEqual(next_division.order, 9)

    def test_removing_limit_preserves_database_invariants(self):
        divisions = self.create_divisions(6)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Division.objects.create(name=divisions[0].name.upper(), description='Повторное название')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Division.objects.create(name='Пустое описание', description='   ')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Division.objects.bulk_create([Division(name='Повтор позиции', normalized_name='повтор позиции', description='Описание', order=divisions[0].order)])
            connection.check_constraints()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Division.objects.filter(pk=divisions[0].pk).update(order=0)
        self.assertEqual(Division.objects.count(), 6)

    def test_only_curator_can_create_even_after_limit_removal(self):
        self.create_divisions(6)
        url = reverse('archive:division_create')
        payload = {'name': 'Недоступный раздел', 'description': 'Описание'}
        self.client.logout()
        self.assertEqual(self.client.post(url, payload).status_code, 302)
        for role in ['READER', 'STUDENT', 'MODERATOR']:
            user = User.objects.create_user(f'{role.lower()}-nav186@example.test', 'Navigation-Test-729!', role=role, full_name='Вымышленный участник')
            self.client.force_login(user)
            self.assertEqual(self.client.post(url, payload).status_code, 403)
        self.assertEqual(Division.objects.count(), 6)


class UnlimitedDivisionMigrationV186Tests(TransactionTestCase):
    previous = ('archive', '0007_letovo_theme')
    current = ('archive', '0008_unlimited_divisions')

    def restore_latest(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def trigger_exists(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_trigger WHERE tgname = 'archive_division_limit' AND NOT tgisinternal")
            return cursor.fetchone()[0] == 1

    def test_upgrade_removes_sql_trigger_and_preserves_existing_divisions(self):
        configure()
        for index in range(5):
            Division.objects.create(name=f'Исходный раздел {index}', description='Описание исходного раздела')
        try:
            MigrationExecutor(connection).migrate([self.previous])
            self.assertTrue(self.trigger_exists())
            with self.assertRaises(IntegrityError), transaction.atomic():
                Division.objects.create(name='Пока недоступный шестой', description='Описание шестого')
            MigrationExecutor(connection).migrate([self.current])
            self.assertFalse(self.trigger_exists())
            sixth = Division.objects.create(name='Доступный шестой', description='Описание шестого')
            self.assertEqual(sixth.order, 6)
            self.assertEqual(Division.objects.count(), 6)
        finally:
            self.restore_latest()

    def test_rollback_with_more_than_five_refuses_without_losing_data(self):
        configure()
        for index in range(7):
            Division.objects.create(name=f'Сохранённый раздел {index}', description='Описание для сохранения')
        before = list(Division.objects.values_list('pk', 'name', 'order'))
        try:
            with self.assertRaisesMessage(DatabaseError, 'Cannot restore the five-division limit'):
                MigrationExecutor(connection).migrate([self.previous])
            self.assertEqual(list(Division.objects.values_list('pk', 'name', 'order')), before)
            self.assertFalse(self.trigger_exists())
            self.assertIn(self.current, MigrationExecutor(connection).loader.applied_migrations)
        finally:
            self.restore_latest()
