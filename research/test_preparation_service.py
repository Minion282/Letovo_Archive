"""Private document reservation remains idempotent under concurrent retries."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import close_old_connections
from django.http import Http404
from django.test import TransactionTestCase

from accounts.models import Membership, User
from archive.models import ArchiveSettings, Bootstrap, Division
from .models import Work, WorkDraft
from .services import prepare_document, save_draft


class PreparationServiceTests(TransactionTestCase):
    def setUp(self):
        Bootstrap.objects.get_or_create(pk=1)
        ArchiveSettings.objects.create(name='Архив', organization='Школа', description='Описание', about='Об архиве')
        self.division = Division.objects.create(name='Исследования', description='Работы участников.')
        self.student = User.objects.create_user('prepare@school.test', 'PreparePass-284!', full_name='Ученик')
        self.other = User.objects.create_user('other@school.test', 'PreparePass-284!', full_name='Другой ученик')
        self.moderator = User.objects.create_user('mod@school.test', 'PreparePass-284!', full_name='Модератор', role='MODERATOR')
        for user in (self.student, self.other, self.moderator):
            Membership.objects.create(user=user, division=self.division, moderator_status='APPROVED')

    def test_retry_after_saved_text_preserves_draft_and_revision(self):
        identity = uuid4()
        work, created = prepare_document(self.student, identity, self.division)
        self.assertTrue(created)
        body = {'type':'doc', 'content':[{'type':'paragraph','content':[{'type':'text','text':'Введённый текст сохраняется.'}]}]}
        saved = save_draft(self.student, work.pk, {'title':'Новое исследование', 'body':body}, work.draft_revision)
        retried, created = prepare_document(self.student, identity, self.division)
        self.assertFalse(created)
        self.assertEqual(retried.draft_revision, saved.draft_revision)
        self.assertEqual(retried.draft.title, 'Новое исследование')
        self.assertEqual(retried.draft.body, saved.draft.body)
        self.assertEqual(Work.objects.count(), 1)
        self.assertEqual(WorkDraft.objects.count(), 1)

    @staticmethod
    def reserve(user_id, token, division_id, barrier):
        close_old_connections()
        try:
            user = User.objects.get(pk=user_id)
            barrier.wait(timeout=10)
            try:
                work, created = prepare_document(user, token, division_id)
                return str(work.pk), created
            except Http404:
                return 'forbidden', False
        finally:
            close_old_connections()

    def test_two_requests_from_one_page_create_exactly_one_draft(self):
        identity = uuid4()
        barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.reserve, self.student.pk, identity, self.division.pk, barrier) for _ in range(2)]
            results = [future.result(timeout=20) for future in futures]
        self.assertEqual({result[0] for result in results}, {str(identity)})
        self.assertEqual(sum(result[1] for result in results), 1)
        self.assertEqual(Work.objects.count(), 1)
        self.assertEqual(WorkDraft.objects.count(), 1)
        self.assertEqual(Work.objects.get().draft_revision, 1)

    def test_cross_account_token_collision_never_grants_access(self):
        identity = uuid4()
        barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.reserve, user.pk, identity, self.division.pk, barrier) for user in (self.student, self.other)]
            results = [future.result(timeout=20) for future in futures]
        self.assertEqual(sorted(result[0] for result in results), sorted([str(identity), 'forbidden']))
        self.assertEqual(Work.objects.count(), 1)
        work = Work.objects.get()
        outsider = self.other if work.owner_id == self.student.pk else self.student
        with self.assertRaises(Http404):
            prepare_document(outsider, identity, self.division)

    def test_moderator_and_inactive_student_cannot_reserve_documents(self):
        with self.assertRaises(PermissionDenied):
            prepare_document(self.moderator, uuid4(), self.division)
        User.objects.filter(pk=self.student.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            prepare_document(self.student, uuid4(), self.division)
        self.assertFalse(Work.objects.exists())

    def test_existing_token_cannot_be_moved_to_another_division(self):
        work, _ = prepare_document(self.student, uuid4(), self.division)
        other_division = Division.objects.create(name='Другой источник', description='Другие исследования.')
        Membership.objects.create(user=self.student, division=other_division)
        with self.assertRaises(Http404):
            prepare_document(self.student, work.pk, other_division)
        work.refresh_from_db()
        self.assertEqual(work.division_id, self.division.pk)
