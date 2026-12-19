"""HTTP coverage for the simplified, role-scoped research dashboard."""
from config.test_helpers import division_fixture
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import Membership
from archive.models import ArchiveSettings, Section
from .models import Work, WorkDraft, WorkVersion


class DashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.curator = User.objects.create_user('dashboard-curator@example.test', 'Dashboard-937!', full_name='Куратор', role='CURATOR')
        cls.moderator = User.objects.create_user('dashboard-moderator@example.test', 'Dashboard-937!', full_name='Модератор', role='MODERATOR', moderator_status='APPROVED')
        cls.other_moderator = User.objects.create_user('dashboard-other@example.test', 'Dashboard-937!', full_name='Другой модератор', role='MODERATOR', moderator_status='APPROVED')
        cls.student = User.objects.create_user('dashboard-student@example.test', 'Dashboard-937!', full_name='Ученик', school_class='10А', assigned_moderator=cls.moderator)
        cls.outsider = User.objects.create_user('dashboard-outsider@example.test', 'Dashboard-937!', full_name='Другой ученик', school_class='11А')
        ArchiveSettings.objects.create(name='Архив для проверки', description='Описание', organization='Вымышленная школа', about='Описание архива', registration_code_hash='unused')
        cls.division = division_fixture()
        cls.section = Section.objects.create(description='Описание категории для тестов.', name='Общество')
        cls.draft = cls.make_work('DRAFT', 'Неотправленный секрет')
        cls.pending = cls.make_work('PENDING_REVIEW', 'На проверке Memory')
        cls.changed = cls.make_work('CHANGES_REQUESTED', 'Отправленная версия')
        WorkDraft.objects.filter(work=cls.changed).update(title='Текущие закрытые правки', abstract='draft-private-token')
        cls.published = cls.make_work('PUBLISHED', 'Опубликованная работа')
        cls.rejected = cls.make_work('REJECTED', 'Отклонённая работа')
        cls.withdrawn = cls.make_work('WITHDRAWN', 'Снятая работа')
        cls.recalled = cls.make_work('DRAFT', 'Отозванный секрет', snapshot=True)
        cls.foreign = cls.make_work('PENDING_REVIEW', 'Чужая работа', owner=cls.outsider)

    @classmethod
    def make_work(cls, status, title, owner=None, snapshot=False):
        owner = owner or cls.student
        work = Work.objects.create(owner=owner)
        metadata = {'title': title, 'abstract': 'Аннотация исследования', 'keywords': 'история, Memory', 'kind': 'RESEARCH', 'research_year': 2024, 'section': cls.section}
        WorkDraft.objects.create(work=work, **metadata)
        changes = {'status': status}
        if status != 'DRAFT' or snapshot:
            version = WorkVersion.objects.create(work=work, number=1, **metadata)
            changes['current_version'] = version
            if status in ('PUBLISHED', 'WITHDRAWN'):
                changes.update(published_version=version, published_at=timezone.now())
        Work.objects.filter(pk=work.pk).update(**changes)
        work.refresh_from_db()
        return work

    def login(self, user):
        self.client.force_login(user)

    def work_ids(self, response):
        return {work.pk for work in response.context['page_obj']}

    def test_moderator_default_queue_and_single_filter(self):
        self.login(self.moderator)
        response = self.client.get(reverse('research:index'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_view'], 'queue')
        self.assertEqual(self.work_ids(response), {self.pending.pk})
        self.assertNotContains(response, 'name="decision"')
        self.assertContains(response, 'name="sort"')
        self.assertNotContains(response, 'name="status"')
        self.assertNotIn('drafts', {tab['key'] for tab in response.context['work_tabs']})

    def test_moderator_cannot_find_drafts_or_other_pupils(self):
        self.login(self.moderator)
        for params in ({'view': 'all'}, {'view': 'drafts'}, {'status': 'DRAFT'}, {'view': 'all', 'q': 'секрет'}):
            response = self.client.get(reverse('research:index'), params)
            self.assertNotIn(self.draft.pk, self.work_ids(response))
            self.assertNotIn(self.recalled.pk, self.work_ids(response))
            self.assertNotIn(self.foreign.pk, self.work_ids(response))
            self.assertNotContains(response, 'Неотправленный секрет')
            self.assertNotContains(response, 'Отозванный секрет')
        self.client.force_login(self.other_moderator)
        self.assertEqual(self.client.get(reverse('research:index'), {'view': 'all'}).context['page_obj'].paginator.count, 0)

    def test_search_uses_draft_for_owner_and_snapshot_for_moderator(self):
        self.login(self.student)
        response = self.client.get(reverse('research:index'), {'q': 'draft-private-token'})
        self.assertEqual(self.work_ids(response), {self.changed.pk})
        self.assertContains(response, 'Текущие закрытые правки')
        self.login(self.moderator)
        response = self.client.get(reverse('research:index'), {'view': 'all', 'q': 'draft-private-token'})
        self.assertEqual(response.context['page_obj'].paginator.count, 0)
        self.assertNotContains(response, 'Текущие закрытые правки')
        snapshot = self.client.get(reverse('research:index'), {'view': 'changes_requested'})
        self.assertContains(snapshot, 'Отправленная версия')
        self.assertNotContains(snapshot, 'Текущие закрытые правки')

    def test_legacy_status_links_keep_their_exact_status(self):
        for user, status, expected in (
            (self.student, 'PUBLISHED', self.published),
            (self.student, 'REJECTED', self.rejected),
            (self.curator, 'WITHDRAWN', self.withdrawn),
            (self.moderator, 'CHANGES_REQUESTED', self.changed),
        ):
            self.login(user)
            response = self.client.get(reverse('research:index'), {'status': status})
            self.assertEqual(self.work_ids(response), {expected.pk})
            self.assertContains(response, 'Сбросить фильтр')
        self.login(self.student)
        response = self.client.get(reverse('research:index'), {'view': 'drafts', 'status': 'PUBLISHED'})
        self.assertEqual(self.work_ids(response), {self.draft.pk, self.recalled.pk})

    def test_closed_works_remain_in_all_without_a_closed_tab_and_curator_overview(self):
        self.login(self.student)
        response = self.client.get(reverse('research:index'), {'view': 'all'})
        self.assertIn(self.rejected.pk, self.work_ids(response))
        self.assertIn(self.withdrawn.pk, self.work_ids(response))
        self.assertNotIn('closed', {tab['key'] for tab in response.context['work_tabs']})
        self.assertNotContains(response, 'Завершённые')
        self.assertContains(response, 'Отклонено')
        self.assertContains(response, 'Снято с публикации')
        old_bookmark = self.client.get(reverse('research:index'), {'view': 'closed'})
        self.assertEqual(self.work_ids(old_bookmark), self.work_ids(response))
        self.assertNotContains(response, self.outsider.email)
        self.login(self.curator)
        response = self.client.get(reverse('research:index'))
        self.assertNotIn('closed', {tab['key'] for tab in response.context['work_tabs']})
        self.assertNotContains(response, 'Завершённые')
        self.assertIn(self.rejected.pk, self.work_ids(response))
        self.assertIn(self.withdrawn.pk, self.work_ids(response))
        self.assertEqual(response.context['overview']['total'], 8)
        self.assertEqual(response.context['overview']['published'], 1)
        self.assertEqual(response.context['overview']['unassigned'], 0)
        self.assertContains(response, '?view=unassigned')
        self.assertContains(response, '?view=pending')
        User = get_user_model()
        User.objects.create_user('inactive-candidate@example.test', 'Dashboard-937!', full_name='Неактивный кандидат', role='MODERATOR', is_active=False)
        inactive = User.objects.create_user('inactive-unassigned@example.test', 'Dashboard-937!', full_name='Неактивный ученик', school_class='10А', is_active=False)
        division_fixture()
        Membership.objects.filter(user__in=[self.outsider, inactive]).update(
            moderator_request_title='Работа ученика', moderator_request_abstract='Аннотация заявки',
        )
        overview = self.client.get(reverse('research:index')).context['overview']
        pending_list = self.client.get(reverse('accounts:users'), {'view': 'pending'}).context['page_obj']
        unassigned_list = self.client.get(reverse('accounts:users'), {'view': 'unassigned'}).context['page_obj']
        self.assertEqual((overview['applications'], overview['unassigned'], pending_list.paginator.count, unassigned_list.paginator.count), (1, 1, 1, 1))

    def test_query_and_tab_survive_pagination_and_query_is_bounded(self):
        for number in range(13):
            self.make_work('PENDING_REVIEW', f'Memory исследование {number}')
        self.login(self.moderator)
        response = self.client.get(reverse('research:index'), {'view': 'all', 'q': 'memory', 'page': 2})
        self.assertEqual(response.context['page_obj'].number, 2)
        self.assertContains(response, 'view=all&amp;q=memory&amp;sort=likes_desc&amp;page=1')
        self.assertEqual(response.context['page_obj'].paginator.count, 18)
        long_query = self.client.get(reverse('research:index'), {'q': 'я' * 250})
        self.assertEqual(len(long_query.context['query']), 200)
        self.assertTrue(long_query.context['query_truncated'])

    def test_query_count_does_not_grow_with_rows(self):
        self.login(self.curator)
        with CaptureQueriesContext(connection) as small:
            self.client.get(reverse('research:index'))
        for number in range(20):
            self.make_work('DRAFT', f'Черновик для списка {number}')
        with CaptureQueriesContext(connection) as large:
            self.client.get(reverse('research:index'))
        self.assertLessEqual(len(large), len(small) + 1)
        self.assertLessEqual(len(large), 16)

    def test_public_heading_is_not_repeated_and_work_year_is_separate(self):
        response = Client().get(reverse('research:public_detail', args=[self.published.pk]))
        self.assertContains(response, '<h1>Опубликованная работа</h1>', count=1, html=True)
        self.assertNotContains(response, '<h2>Опубликованная работа</h2>', html=True)
        self.assertContains(response, 'Год работы')
        self.assertContains(response, '2024')
        self.assertContains(response, 'Опубликовано')
        self.assertNotContains(response, self.student.email)
        self.assertNotContains(response, self.student.school_class)

    def test_candidate_is_redirected_and_inactive_session_revoked(self):
        User = get_user_model()
        candidate = User.objects.create_user('candidate-list@example.test', 'Dashboard-937!', full_name='Кандидат', role='MODERATOR')
        self.login(candidate)
        self.assertRedirects(self.client.get(reverse('research:index')), reverse('accounts:choose_division'), fetch_redirect_response=False)
        self.login(self.student)
        User.objects.filter(pk=self.student.pk).update(is_active=False)
        self.assertEqual(self.client.get(reverse('research:index')).status_code, 302)
