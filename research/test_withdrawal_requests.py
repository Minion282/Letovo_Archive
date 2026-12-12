from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.core.exceptions import ValidationError
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from . import test_deletion_v189 as fixtures
from .models import Notification, WithdrawalRequest, Work, WorkEvent
from .services import change_visibility, decide_withdrawal_request, request_withdrawal


class WithdrawalRequestTests(TestCase):
    setUp = fixtures.PermanentDeletionTests.setUp
    work = fixtures.PermanentDeletionTests.work

    def test_submission_and_approval_preserve_history_and_hide_public_files(self):
        work = self.work('PUBLISHED')
        public = reverse('research:public_detail', args=[work.pk])
        request = reverse('research:request_withdrawal', args=[work.pk])
        queue = reverse('research:withdrawal_requests')
        guest = Client()
        self.assertContains(self.client.get(public), request)
        self.assertContains(self.curator_client.get(public), reverse('research:visibility', args=[work.pk]))
        self.assertNotContains(guest.get(public), request)
        self.assertContains(self.client.get(reverse('research:index'), {'view': 'published'}), request)
        self.assertContains(self.client.get(request), 'Причина (необязательно)')
        for _ in range(2):
            self.assertEqual(self.client.post(request, {'reason': 'Личная причина ученика'}).status_code, 302)
        application = WithdrawalRequest.objects.get(work=work)
        self.assertEqual(application.status, WithdrawalRequest.Status.PENDING)
        self.assertContains(self.client.get(public), 'Запрос на снятие ожидает решения')
        self.assertNotContains(guest.get(public), self.student.email)
        self.assertContains(self.curator_client.get(reverse('research:index')), 'Запросы на снятие с публикации')
        listing = self.curator_client.get(queue)
        self.assertContains(listing, self.student.email)
        self.assertContains(listing, 'Личная причина ученика')
        decide = reverse('research:decide_withdrawal', args=[work.pk, application.pk])
        self.assertEqual(self.curator_client.post(decide, {'action': 'approve'}).status_code, 302)
        application.refresh_from_db()
        work.refresh_from_db()
        self.assertEqual(application.status, WithdrawalRequest.Status.APPROVED)
        self.assertEqual(work.status, Work.Status.WITHDRAWN)
        self.assertEqual(work.versions.count(), 1)
        self.assertEqual(guest.get(public).status_code, 404)
        self.assertEqual(guest.get(reverse('research:public_download', args=[work.pk])).status_code, 404)
        self.assertTrue(work.published_version.main_file.storage.exists(work.published_version.main_file.name))
        self.assertTrue(Notification.objects.filter(user=self.student, work=work, event__action='WITHDRAWN').exists())
        self.assertNotContains(self.curator_client.get(queue), self.student.email)
        self.assertNotContains(self.mod_client.get(reverse('research:detail', args=[work.pk])), application.reason)

    def test_denial_keeps_publication_and_allows_later_request(self):
        work = self.work('PUBLISHED')
        request_withdrawal(self.student, work.pk)
        declined = WithdrawalRequest.objects.get(work=work)
        decide_withdrawal_request(self.curator, work.pk, declined.pk, 'deny')
        declined.refresh_from_db()
        self.assertEqual(declined.status, WithdrawalRequest.Status.DENIED)
        work.refresh_from_db()
        self.assertEqual(work.status, Work.Status.PUBLISHED)
        self.assertTrue(Notification.objects.filter(user=self.student, work=work, event__action='WITHDRAWAL_DENIED').exists())
        self.assertTrue(request_withdrawal(self.student, work.pk))
        with self.assertRaises(ValidationError):
            decide_withdrawal_request(self.curator, work.pk, declined.pk, 'approve')
        self.assertEqual(work.withdrawal_requests.filter(status=WithdrawalRequest.Status.PENDING).count(), 1)

    def test_request_and_decision_scopes_csrf_and_student_delete(self):
        work = self.work('PUBLISHED')
        create = reverse('research:request_withdrawal', args=[work.pk])
        queue = reverse('research:withdrawal_requests')
        for client in (self.other_client, self.mod_client, self.curator_client):
            self.assertEqual(client.post(create, {}).status_code, 404)
        request_withdrawal(self.student, work.pk)
        application = work.withdrawal_requests.get()
        decide = reverse('research:decide_withdrawal', args=[work.pk, application.pk])
        for client in (self.client, self.other_client, self.mod_client):
            self.assertEqual(client.get(queue).status_code, 404)
            self.assertEqual(client.post(decide, {'action': 'approve'}).status_code, 404)
        self.assertEqual(self.curator_client.get(decide).status_code, 405)
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.curator)
        self.assertEqual(secure.post(decide, {'action': 'approve'}).status_code, 403)
        self.assertEqual(self.client.post(reverse('research:delete', args=[work.pk]), {
            'confirm': 'on', 'expected_revision': work.draft_revision, 'expected_status': work.status,
        }).status_code, 404)
        self.assertEqual(Client().get(reverse('research:public_detail', args=[work.pk])).status_code, 200)
        self.assertEqual(work.withdrawal_requests.get().status, WithdrawalRequest.Status.PENDING)

    def test_direct_withdrawal_resolves_request_and_student_can_delete_afterward(self):
        work = self.work('PUBLISHED')
        request_withdrawal(self.student, work.pk)
        work = change_visibility(self.curator, work.pk, Work.Status.PUBLISHED, 'withdraw', 'Согласовано', True)
        self.assertEqual(work.withdrawal_requests.get().status, WithdrawalRequest.Status.APPROVED)
        response = self.client.post(reverse('research:delete', args=[work.pk]), {
            'confirm': 'on', 'expected_revision': work.draft_revision, 'expected_status': work.status,
        })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(WithdrawalRequest.objects.filter(work_id=work.pk).exists())


class ConcurrentWithdrawalTests(TransactionTestCase):
    setUp = fixtures.PermanentDeletionTests.setUp
    work = fixtures.PermanentDeletionTests.work

    def test_simultaneous_submission_and_decision_are_each_recorded_once(self):
        work = self.work('PUBLISHED')
        barrier = Barrier(2)

        def race(operation):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                try:
                    return operation()
                except ValidationError:
                    return 'already decided'
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            submit = lambda: request_withdrawal(self.student, work.pk)
            self.assertCountEqual(pool.map(race, (submit, submit)), (True, False))
            application = work.withdrawal_requests.get()
            approve = lambda: decide_withdrawal_request(self.curator, work.pk, application.pk, 'approve')
            self.assertCountEqual(pool.map(race, (approve, approve)), (None, 'already decided'))
        self.assertEqual(WorkEvent.objects.filter(work=work, action='WITHDRAWN').count(), 1)
