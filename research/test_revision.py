"""HTTP, transaction and security regressions for recall and research year."""
from config.test_helpers import division_fixture, DOCUMENT_BODY
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, IntegrityError, close_old_connections, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from archive.models import ArchiveSettings, Bootstrap, Section
from . import services
from .models import ModerationDecision, Notification, Work, WorkDraft, WorkEvent, WorkVersion
from .test_files import document_bytes


class RevisionFixture:
    def setUp(self):
        super().setUp()
        self.media = TemporaryDirectory(prefix='ivr-revision-')
        self.addCleanup(self.media.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=self.media.name))
        Bootstrap.objects.get_or_create(pk=1)
        self.curator = User.objects.create_user('curator@revision.test', 'RevisionPass7!', full_name='Вымышленный куратор', role='CURATOR')
        self.moderator = User.objects.create_user('moderator@revision.test', 'RevisionPass7!', full_name='Вымышленный модератор', role='MODERATOR', moderator_status='APPROVED')
        self.student = User.objects.create_user('student@revision.test', 'RevisionPass7!', full_name='Вымышленный ученик', role='STUDENT', school_class='10А', assigned_moderator=self.moderator)
        self.outsider = User.objects.create_user('other@revision.test', 'RevisionPass7!', full_name='Другой ученик', role='STUDENT', school_class='11А')
        ArchiveSettings.objects.create(name='Локальный архив', description='Тесты', organization='Вымышленная школа', about='Тесты изменений')
        self.division = division_fixture()
        self.division.uses_topics = False
        self.division.save(update_fields=['uses_topics'])
        self.section = Section.objects.create(description='Описание категории для тестов.', name='История')
        self.client.force_login(self.student)
        self.mod_client = Client()
        self.mod_client.force_login(self.moderator)
        self.curator_client = Client()
        self.curator_client.force_login(self.curator)

    def draft_payload(self, year=2001):
        return {'document_body': DOCUMENT_BODY, 'title':'История школьной библиотеки', 'abstract':'Вымышленное историческое исследование.', 'kind':'RESEARCH', 'section':self.section.pk, 'keywords':'история, библиотека', 'research_year':year, 'public_author':'', 'expected_revision':0, 'main_file':SimpleUploadedFile('История.PDF', document_bytes('pdf'), content_type='application/octet-stream')}

    def draft(self, year=2001):
        response = self.client.post(reverse('research:new'), self.draft_payload(year))
        self.assertEqual(response.status_code, 302, response.content[:3000])
        return Work.objects.filter(owner=self.student).latest('created_at')

    def pending(self, year=2001):
        work = self.draft(year)
        response = self.client.post(reverse('research:submit', args=[work.pk]), {'expected_revision':work.draft_revision, 'confirm':'on'})
        self.assertEqual(response.status_code, 302, response.content[:3000])
        work.refresh_from_db()
        return work

    def recall_data(self, work):
        return {'expected_version':str(work.current_version_id), 'confirm':'on'}

    def decision_data(self, work, action='APPROVED'):
        return {'version_pk':str(work.current_version_id), 'action':action, 'comment':'Причина решения.' if action != 'APPROVED' else '', 'confirm':'on'}


class RecallAndYearTests(RevisionFixture, TestCase):
    def test_recall_hides_entire_work_then_resubmits_next_immutable_version(self):
        work = self.pending()
        original_version = work.current_version
        original_file = work.draft.main_file.name
        url = reverse('research:recall', args=[work.pk])
        self.assertContains(self.client.get(url), 'Отозвать работу в черновик')
        work.refresh_from_db()
        self.assertEqual(work.status, 'PENDING_REVIEW')
        self.assertEqual(self.client.post(url, self.recall_data(work)).status_code, 302)
        work.refresh_from_db()
        self.assertEqual(work.status, 'DRAFT')
        self.assertEqual(work.current_version_id, original_version.pk)
        self.assertEqual(work.draft.main_file.name, original_file)
        self.assertTrue(work.draft.main_file.storage.exists(original_file))
        self.assertEqual(work.draft.research_year, 2001)
        self.assertEqual(WorkEvent.objects.filter(work=work, action='SUBMISSION_RECALLED').count(), 1)
        for route, args in [('detail',[work.pk]), ('version_download',[work.pk, original_version.pk]), ('draft_download',[work.pk])]:
            self.assertEqual(self.mod_client.get(reverse('research:'+route, args=args)).status_code, 404)
        self.assertEqual(self.mod_client.post(reverse('research:decision', args=[work.pk]), self.decision_data(work)).status_code, 404)
        self.assertNotContains(self.mod_client.get(reverse('research:index') + '?status=all'), work.title)
        self.assertEqual(self.curator_client.get(reverse('research:detail', args=[work.pk])).status_code, 200)
        self.assertContains(self.client.post(url, self.recall_data(work)), 'Работа уже отозвана')
        self.assertEqual(WorkEvent.objects.filter(work=work, action='SUBMISSION_RECALLED').count(), 1)
        self.assertEqual(self.client.post(reverse('research:submit', args=[work.pk]), {'expected_revision':work.draft_revision, 'confirm':'on'}).status_code, 302)
        work.refresh_from_db()
        self.assertEqual(work.status, 'PENDING_REVIEW')
        self.assertEqual(work.current_version.number, 2)
        self.assertNotEqual(work.current_version_id, original_version.pk)
        self.assertEqual(work.current_version.research_year, 2001)
        response = self.mod_client.get(reverse('research:version_download', args=[work.pk,original_version.pk]))
        self.assertEqual(response.status_code, 200)
        b''.join(response.streaming_content)
        self.assertEqual(work.versions.count(), 2)

    def test_recall_role_version_confirmation_and_csrf_guards(self):
        work = self.pending()
        url = reverse('research:recall', args=[work.pk])
        other = Client()
        other.force_login(self.outsider)
        for client in (other, self.mod_client, self.curator_client):
            self.assertEqual(client.post(url, self.recall_data(work)).status_code, 404)
        self.assertEqual(self.client.post(url, {'expected_version':work.current_version_id}).status_code, 200)
        other_work = self.pending()
        self.assertContains(self.client.post(url, {'expected_version':other_work.current_version_id, 'confirm':'on'}), 'версия устарела')
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.student)
        self.assertEqual(csrf_client.post(url, self.recall_data(work)).status_code, 403)
        self.assertEqual(self.client.put(url).status_code, 405)
        work.refresh_from_db()
        self.assertEqual(work.status, 'PENDING_REVIEW')
        self.assertFalse(WorkEvent.objects.filter(work=work, action='SUBMISSION_RECALLED').exists())

    def test_only_pending_student_work_can_be_recalled(self):
        for action, status in [('APPROVED','PUBLISHED'), ('REJECTED','REJECTED'), ('CHANGES_REQUESTED','CHANGES_REQUESTED')]:
            with self.subTest(action=action):
                work = self.pending()
                self.assertEqual(self.mod_client.post(reverse('research:decision', args=[work.pk]), self.decision_data(work, action)).status_code, 302)
                response = self.client.post(reverse('research:recall', args=[work.pk]), self.recall_data(work))
                self.assertContains(response, 'Отзыв недоступен')
                work.refresh_from_db()
                self.assertEqual(work.status, status)
        self.assertEqual(WorkEvent.objects.filter(action='SUBMISSION_RECALLED').count(), 0)

    def test_year_validated_as_metadata_and_distinct_from_publication_date(self):
        for invalid_year in (1899, timezone.localdate().year + 1):
            response = self.client.post(reverse('research:new'), self.draft_payload(invalid_year))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, '1900')
        self.assertFalse(Work.objects.exists())
        work = self.pending(1998)
        self.assertEqual(work.current_version.research_year, 1998)
        self.assertEqual(self.mod_client.post(reverse('research:decision', args=[work.pk]), self.decision_data(work)).status_code, 302)
        work.refresh_from_db()
        self.assertEqual(timezone.localtime(work.published_at).year, timezone.localdate().year)
        guest = Client()
        self.assertContains(guest.get(reverse('research:public_detail', args=[work.pk])), '1998')
        self.assertContains(guest.get(reverse('archive:catalog') + '?year=1998'), work.title)
        self.assertNotContains(guest.get(reverse('archive:catalog') + f'?year={timezone.localdate().year}'), work.title)
        with self.assertRaises(DatabaseError), transaction.atomic():
            WorkVersion.objects.filter(pk=work.current_version_id).update(research_year=1999)

    def test_empty_year_draft_allowed_but_publication_blocked_and_db_range_guarded(self):
        work = self.draft('')
        self.assertIsNone(work.draft.research_year)
        response = self.client.post(reverse('research:submit', args=[work.pk]), {'expected_revision':work.draft_revision, 'confirm':'on'})
        self.assertContains(response, 'Укажите год работы')
        work.refresh_from_db()
        self.assertEqual(work.status, 'DRAFT')
        self.assertEqual(work.versions.count(), 0)
        with self.assertRaises(IntegrityError), transaction.atomic():
            WorkDraft.objects.filter(work=work).update(research_year=1899)
        self.assertIsNone(WorkDraft.objects.get(work=work).research_year)


class RecallConcurrencyTests(RevisionFixture, TransactionTestCase):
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

    def test_two_recalls_create_one_event_and_preserve_snapshot(self):
        work = self.pending()
        barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.threaded_post, self.student.pk, reverse('research:recall', args=[work.pk]), self.recall_data(work), barrier) for _ in range(2)]
            results = [future.result(timeout=15) for future in futures]
        self.assertEqual(sorted(results), [200,302])
        work.refresh_from_db()
        self.assertEqual(work.status, 'DRAFT')
        self.assertEqual(work.versions.count(), 1)
        self.assertEqual(WorkEvent.objects.filter(work=work, action='SUBMISSION_RECALLED').count(), 1)
        self.assertFalse(Notification.objects.filter(work=work).exists())

    def test_recall_and_approval_have_one_effective_action(self):
        work = self.pending()
        barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            recalled = pool.submit(self.threaded_post, self.student.pk, reverse('research:recall', args=[work.pk]), self.recall_data(work), barrier)
            decided = pool.submit(self.threaded_post, self.moderator.pk, reverse('research:decision', args=[work.pk]), self.decision_data(work), barrier)
            statuses = [recalled.result(timeout=15), decided.result(timeout=15)]
        self.assertEqual(statuses.count(302), 1)
        self.assertIn(next(status for status in statuses if status != 302), [200,404])
        work.refresh_from_db()
        self.assertIn(work.status, ['DRAFT','PUBLISHED'])
        self.assertEqual(WorkEvent.objects.filter(work=work, action__in=['APPROVED','SUBMISSION_RECALLED']).count(), 1)
        self.assertEqual(ModerationDecision.objects.filter(version__work=work).count(), int(work.status == 'PUBLISHED'))
        self.assertEqual(Notification.objects.filter(work=work).count(), int(work.status == 'PUBLISHED'))
        self.assertTrue(work.current_version.main_file.storage.exists(work.current_version.main_file.name))

    def test_recall_committed_before_waiting_moderator_revokes_stale_response(self):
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
                    future = pool.submit(self.threaded_post, self.moderator.pk, reverse('research:decision', args=[work.pk]), self.decision_data(work))
                    self.assertTrue(reached_lock.wait(timeout=10))
                    self.assertEqual(self.client.post(reverse('research:recall', args=[work.pk]), self.recall_data(work)).status_code, 302)
            self.assertEqual(future.result(timeout=15), 404)
        self.assertFalse(ModerationDecision.objects.filter(version__work=work).exists())
        work.refresh_from_db()
        self.assertEqual(work.status, 'DRAFT')


class ResearchYearMigrationTests(TransactionTestCase):
    def test_existing_snapshots_backfilled_without_changing_publication_or_immutability(self):
        from datetime import datetime
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        source = ('research', '0002_immutable_versions')
        target = ('research', '0003_research_year_and_recall')
        executor = MigrationExecutor(connection)
        executor.migrate([source])
        latest_targets = executor.loader.graph.leaf_nodes()
        try:
            from archive.models import Division
            ArchiveSettings.objects.create(name='Прежний архив', description='Описание', organization='Школа', about='Архив работ')
            Bootstrap.objects.get_or_create(pk=1)
            Division.objects.create(name='Основной раздел', description='Прежние работы.')
            old_apps = executor.loader.project_state([source]).apps
            OldUser = old_apps.get_model('accounts', 'User')
            OldWork = old_apps.get_model('research', 'Work')
            OldDraft = old_apps.get_model('research', 'WorkDraft')
            OldVersion = old_apps.get_model('research', 'WorkVersion')
            owner = OldUser.objects.create(email='legacy@revision.test', full_name='Вымышленный прежний автор', password='!', role='STUDENT')
            work = OldWork.objects.create(owner_id=owner.pk)
            version = OldVersion.objects.create(work_id=work.pk, number=1, title='Прежняя публикация', main_file='documents/legacy.pdf')
            actual_publication = timezone.make_aware(datetime(2004, 6, 15, 12), timezone.get_default_timezone())
            OldWork.objects.filter(pk=work.pk).update(status='PUBLISHED', current_version_id=version.pk, published_version_id=version.pk, published_at=actual_publication)
            draft = OldDraft.objects.create(work_id=work.pk, title='Прежняя публикация', main_file='documents/legacy.pdf')
            pending_work = OldWork.objects.create(owner_id=owner.pk)
            pending_version = OldVersion.objects.create(work_id=pending_work.pk, number=1, title='Прежняя отправка', main_file='documents/pending.pdf')
            OldWork.objects.filter(pk=pending_work.pk).update(status='PENDING_REVIEW', current_version_id=pending_version.pk)
            draft_only_work = OldWork.objects.create(owner_id=owner.pk)
            draft_only = OldDraft.objects.create(work_id=draft_only_work.pk, title='Неполный черновик')
            executor = MigrationExecutor(connection)
            executor.migrate([target])
            new_apps = executor.loader.project_state([target]).apps
            NewVersion = new_apps.get_model('research', 'WorkVersion')
            NewDraft = new_apps.get_model('research', 'WorkDraft')
            NewWork = new_apps.get_model('research', 'Work')
            self.assertEqual(NewVersion.objects.get(pk=version.pk).research_year, 2004)
            self.assertEqual(NewDraft.objects.get(pk=draft.pk).research_year, 2004)
            self.assertEqual(NewVersion.objects.get(pk=pending_version.pk).research_year, timezone.localtime(pending_version.submitted_at).year)
            self.assertEqual(NewDraft.objects.get(pk=draft_only.pk).research_year, timezone.localdate().year)
            self.assertEqual(NewWork.objects.get(pk=work.pk).published_at, actual_publication)
            self.assertEqual(NewVersion.objects.get(pk=version.pk).main_file.name, 'documents/legacy.pdf')
            with self.assertRaises(DatabaseError), transaction.atomic():
                NewVersion.objects.filter(pk=version.pk).update(research_year=2005)
        finally:
            MigrationExecutor(connection).migrate(latest_targets)
