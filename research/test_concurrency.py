"""PostgreSQL HTTP regressions for stale forms, assignments and concurrent writes."""
from config.test_helpers import division_fixture, DOCUMENT_BODY
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, transaction
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse

from accounts.models import User
from archive.models import ArchiveSettings, Bootstrap, Section
from . import services
from .models import ModerationDecision, Notification, Work, WorkEvent, WorkVersion
from .test_files import document_bytes


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'], SETUP_TOKEN='concurrency-test-token')
class WorkflowConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.media = TemporaryDirectory(prefix='ivr-concurrency-')
        self.addCleanup(self.media.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=self.media.name))
        Bootstrap.objects.get_or_create(pk=1)
        self.curator_client = Client()
        self.assertEqual(self.curator_client.post(reverse('accounts:curator_register'), {
            'full_name': 'Вымышленный куратор', 'email': 'curator@example.test',
            'password1': 'ArchiveConcurrency-793!', 'password2': 'ArchiveConcurrency-793!',
            'setup_token': 'concurrency-test-token',
        }).status_code, 302)
        self.curator = User.objects.get(role='CURATOR')
        config = ArchiveSettings(name='Тестовый архив', description='Описание', organization='Вымышленная школа', about='Локальные тесты')
        config.set_registration_code('ConcurArchiveCode-623!')
        config.save()
        self.old_moderator = User.objects.create_user('old@example.test', 'Password-872!', full_name='Первый модератор', role='MODERATOR', moderator_status='APPROVED')
        self.new_moderator = User.objects.create_user('new@example.test', 'Password-872!', full_name='Новый модератор', role='MODERATOR', moderator_status='APPROVED')
        self.student = User.objects.create_user('pupil@example.test', 'Password-872!', full_name='Вымышленный ученик', school_class='10А')
        self.outsider = User.objects.create_user('outsider@example.test', 'Password-872!', full_name='Другой ученик', school_class='11А')
        self.division = division_fixture()
        self.division.uses_topics = False
        self.division.save(update_fields=['uses_topics'])
        self.section = Section.objects.create(description='Исторические исследования.', name='История')
        self.student_client = Client()
        self.student_client.force_login(self.student)
        self.old_client = Client()
        self.old_client.force_login(self.old_moderator)
        self.new_client = Client()
        self.new_client.force_login(self.new_moderator)
        self.outsider_client = Client()
        self.outsider_client.force_login(self.outsider)
        self.assertEqual(self.student_client.post(reverse('accounts:moderator_request', args=[self.division.pk]), {
            'title': 'Исследование школьной библиотеки', 'abstract': 'Описание для подбора модератора',
        }).status_code, 302)
        self.assertEqual(self.curator_client.post(reverse('accounts:assignment', args=[self.student.pk]), {'moderator': self.old_moderator.pk, 'work': self.draft().pk}).status_code, 302)

    def draft(self):
        response = self.student_client.post(reverse('research:new'), {
            'document_body': DOCUMENT_BODY, 'expected_revision': 0, 'title': 'Вымышленная история школьной библиотеки',
            'abstract': 'Описание вымышленного исследования.', 'kind': 'RESEARCH',
            'section': self.section.pk, 'keywords': 'история, Library',
            'main_file': SimpleUploadedFile('Вымышленная_работа.PDF', document_bytes('pdf'), content_type='application/octet-stream'),
        })
        self.assertEqual(response.status_code, 302)
        return Work.objects.filter(owner=self.student).latest('created_at')

    def pending(self):
        work = self.draft()
        self.assertEqual(self.student_client.post(reverse('research:submit', args=[work.pk]), {'expected_revision': work.draft_revision, 'confirm': 'on'}).status_code, 302)
        work.refresh_from_db()
        return work

    @staticmethod
    def decision_data(work, action='APPROVED', comment=''):
        return {'version_pk': str(work.current_version_id), 'action': action, 'comment': comment, 'confirm': 'on'}

    @staticmethod
    def threaded_post(user_id, url, data, barrier=None):
        close_old_connections()
        try:
            client = Client()
            client.force_login(User.objects.get(pk=user_id))
            if barrier:
                barrier.wait(timeout=10)
            return client.post(url, data).status_code
        finally:
            close_old_connections()

    def test_two_simultaneous_decisions_create_one_decision_event_and_notification(self):
        work = self.pending()
        url = reverse('research:decision', args=[work.pk])
        data = self.decision_data(work)
        barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.threaded_post(self.old_moderator.pk, url, data, barrier), range(2)))
        self.assertEqual(sorted(results), [200, 302])
        work.refresh_from_db()
        self.assertEqual(work.status, 'PUBLISHED')
        self.assertEqual(work.published_version_id, work.current_version_id)
        self.assertEqual(ModerationDecision.objects.filter(version__work=work).count(), 1)
        self.assertEqual(WorkEvent.objects.filter(work=work, action='APPROVED').count(), 1)
        self.assertEqual(Notification.objects.filter(work=work).count(), 1)
        self.assertEqual(self.old_client.post(url, data).status_code, 200)
        self.assertEqual(ModerationDecision.objects.filter(version__work=work).count(), 1)
        self.assertEqual(Notification.objects.filter(work=work).count(), 1)

    def test_two_simultaneous_submissions_create_one_snapshot(self):
        work = self.draft()
        url = reverse('research:submit', args=[work.pk])
        data = {'expected_revision': work.draft_revision, 'confirm': 'on'}
        barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.threaded_post(self.student.pk, url, data, barrier), range(2)))
        self.assertEqual(results.count(302), 1)
        self.assertIn(next(result for result in results if result != 302), [200, 409])
        work.refresh_from_db()
        self.assertEqual(work.status, 'PENDING_REVIEW')
        self.assertEqual(WorkVersion.objects.filter(work=work).count(), 1)
        self.assertEqual(WorkEvent.objects.filter(work=work, action='SUBMITTED').count(), 1)

    def test_reassignment_commits_before_waiting_old_decision_and_revokes_files(self):
        work = self.pending()
        reached_lock = Event()
        real_locked_work = services.locked_work

        def signal_then_lock(pk):
            reached_lock.set()
            return real_locked_work(pk)

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                User.objects.select_for_update().get(pk=self.student.pk)
                with patch('research.services.locked_work', side_effect=signal_then_lock):
                    future = pool.submit(self.threaded_post, self.old_moderator.pk, reverse('research:decision', args=[work.pk]), self.decision_data(work))
                    self.assertTrue(reached_lock.wait(timeout=10), 'Старый запрос не дошёл до блокировки ученика.')
                    response = self.curator_client.post(reverse('accounts:assignment', args=[self.student.pk]), {'moderator': self.new_moderator.pk, 'work': work.pk})
                    self.assertEqual(response.status_code, 302)
            old_result = future.result(timeout=15)
        self.assertEqual(old_result, 404)
        work.refresh_from_db()
        self.assertEqual(work.status, 'PENDING_REVIEW')
        self.assertFalse(ModerationDecision.objects.filter(version__work=work).exists())
        self.assertFalse(Notification.objects.filter(work=work).exists())
        self.assertEqual(self.old_client.get(reverse('research:detail', args=[work.pk])).status_code, 404)
        self.assertEqual(self.old_client.get(reverse('research:version_download', args=[work.pk, work.current_version_id])).status_code, 404)
        self.assertEqual(self.new_client.get(reverse('research:detail', args=[work.pk])).status_code, 200)
        file_response = self.new_client.get(reverse('research:version_download', args=[work.pk, work.current_version_id]))
        self.assertEqual(file_response.status_code, 200)
        file_response.close()
        self.assertEqual(self.new_client.post(reverse('research:decision', args=[work.pk]), self.decision_data(work)).status_code, 302)
        self.assertEqual(ModerationDecision.objects.get(version__work=work).moderator_id, self.new_moderator.pk)

    def test_stale_and_substituted_version_ids_do_not_decide_new_version(self):
        work = self.pending()
        old_version_id = work.current_version_id
        self.assertEqual(self.old_client.post(reverse('research:decision', args=[work.pk]), self.decision_data(work, 'CHANGES_REQUESTED', 'Добавьте источники.')).status_code, 302)
        work.refresh_from_db()
        self.assertEqual(self.student_client.post(reverse('research:edit', args=[work.pk]), {
            'expected_revision': work.draft_revision, 'title': 'Исправленное исследование',
            'abstract': 'Описание дополнено источниками.', 'kind': 'RESEARCH', 'section': self.section.pk, 'keywords': 'История, источники',
        }).status_code, 302)
        work.refresh_from_db()
        self.assertEqual(self.student_client.post(reverse('research:submit', args=[work.pk]), {'expected_revision': work.draft_revision, 'confirm': 'on'}).status_code, 302)
        work.refresh_from_db()
        self.assertNotEqual(work.current_version_id, old_version_id)
        stale = self.decision_data(work)
        stale['version_pk'] = str(old_version_id)
        self.assertEqual(self.old_client.post(reverse('research:decision', args=[work.pk]), stale).status_code, 200)
        other = self.pending()
        tampered = self.decision_data(work)
        tampered['version_pk'] = str(other.current_version_id)
        self.assertEqual(self.old_client.post(reverse('research:decision', args=[work.pk]), tampered).status_code, 200)
        work.refresh_from_db()
        self.assertEqual(work.status, 'PENDING_REVIEW')
        self.assertEqual(ModerationDecision.objects.filter(version__work=work).count(), 1)
        self.assertEqual(Notification.objects.filter(work=work).count(), 1)
        self.assertEqual(self.old_client.post(reverse('research:decision', args=[work.pk]), self.decision_data(work)).status_code, 302)
        self.assertEqual(Notification.objects.filter(work=work).count(), 2)

    def test_role_and_object_substitution_never_reveal_drafts_or_notifications(self):
        draft = self.draft()
        for client in [self.old_client, self.new_client, self.outsider_client]:
            self.assertEqual(client.get(reverse('research:detail', args=[draft.pk])).status_code, 404)
            self.assertEqual(client.get(reverse('research:draft_download', args=[draft.pk])).status_code, 404)
            self.assertEqual(client.post(reverse('research:edit', args=[draft.pk]), {'title': 'Подмена', 'expected_revision': draft.draft_revision}).status_code, 404)
        work = self.pending()
        for client in [self.student_client, self.outsider_client, self.curator_client]:
            self.assertEqual(client.post(reverse('research:decision', args=[work.pk]), self.decision_data(work)).status_code, 404)
        self.assertEqual(self.student_client.post(reverse('research:visibility', args=[work.pk]), {'action': 'restore', 'expected_status': 'WITHDRAWN', 'confirm': 'on'}).status_code, 404)
        self.assertEqual(self.old_client.post(reverse('research:decision', args=[work.pk]), self.decision_data(work, 'REJECTED', 'Недостаточно источников.')).status_code, 302)
        notification = Notification.objects.get(work=work)
        self.assertEqual(self.outsider_client.post(reverse('research:notification_read', args=[notification.pk])).status_code, 404)
        notification.refresh_from_db()
        self.assertIsNone(notification.read_at)
        self.assertEqual(self.student_client.post(reverse('research:notification_read', args=[notification.pk])).status_code, 302)
        notification.refresh_from_db()
        self.assertIsNotNone(notification.read_at)

    def test_duplicate_visibility_requests_keep_one_withdrawal_and_notification(self):
        work = self.pending()
        self.old_client.post(reverse('research:decision', args=[work.pk]), self.decision_data(work))
        url = reverse('research:visibility', args=[work.pk])
        data = {'action': 'withdraw', 'expected_status': 'PUBLISHED', 'reason': 'Проверка разрешения на публикацию.', 'confirm': 'on'}
        barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.threaded_post(self.curator.pk, url, data, barrier), range(2)))
        self.assertEqual(sorted(results), [200, 302])
        work.refresh_from_db()
        self.assertEqual(work.status, 'WITHDRAWN')
        self.assertEqual(WorkEvent.objects.filter(work=work, action='WITHDRAWN').count(), 1)
        self.assertEqual(Notification.objects.filter(work=work).count(), 2)
        self.assertEqual(Client().get(reverse('research:public_detail', args=[work.pk])).status_code, 404)
        self.assertEqual(Client().get(reverse('research:public_download', args=[work.pk])).status_code, 404)

    def test_deactivation_revokes_an_edit_waiting_for_the_student_lock(self):
        work = self.draft()
        original_title = work.draft.title
        original_revision = work.draft_revision
        reached_lock = Event()
        real_locked_work = services.locked_work

        def signal_then_lock(pk):
            reached_lock.set()
            return real_locked_work(pk)

        data = {'expected_revision': original_revision, 'title': 'Изменение из старой сессии', 'abstract': 'Новые данные', 'kind': 'RESEARCH', 'section': self.section.pk}

        def post_from_existing_session():
            close_old_connections()
            try:
                return self.student_client.post(reverse('research:edit', args=[work.pk]), data).status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                User.objects.select_for_update().get(pk=self.student.pk)
                with patch('research.services.locked_work', side_effect=signal_then_lock):
                    future = pool.submit(post_from_existing_session)
                    self.assertTrue(reached_lock.wait(timeout=10))
                    self.assertEqual(self.curator_client.post(reverse('accounts:toggle_active', args=[self.student.pk])).status_code, 302)
            self.assertEqual(future.result(timeout=15), 403)
        work.refresh_from_db()
        self.assertEqual(work.draft_revision, original_revision)
        self.assertEqual(work.draft.title, original_title)

    def test_conflicting_concurrent_decisions_keep_consistent_status_and_event(self):
        work = self.pending()
        url = reverse('research:decision', args=[work.pk])
        barrier = Barrier(2)
        decisions = [self.decision_data(work), self.decision_data(work, 'CHANGES_REQUESTED', 'Дополните список источников.')]
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.threaded_post, self.old_moderator.pk, url, data, barrier) for data in decisions]
            results = [future.result(timeout=15) for future in futures]
        self.assertEqual(sorted(results), [200, 302])
        decision = ModerationDecision.objects.get(version__work=work)
        work.refresh_from_db()
        self.assertEqual(work.status, 'PUBLISHED' if decision.action == 'APPROVED' else 'CHANGES_REQUESTED')
        self.assertEqual(WorkEvent.objects.filter(work=work).exclude(action='SUBMITTED').count(), 1)
        self.assertEqual(Notification.objects.filter(work=work).count(), 1)
        if decision.action == 'APPROVED':
            self.assertEqual(work.published_version_id, decision.version_id)
        else:
            self.assertIsNone(work.published_version_id)
