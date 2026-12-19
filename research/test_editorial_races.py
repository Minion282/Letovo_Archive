"""Concurrent review edits and restoration never overwrite immutable versions."""
import copy
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import close_old_connections
from django.http import Http404
from django.test import TransactionTestCase, override_settings
from django.urls import reverse

from accounts.models import User
from archive.models import Topic
from . import services, test_concurrency as support
from .models import ModerationDecision, Notification, Work, WorkEvent, WorkVersion


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'], SETUP_TOKEN='concurrency-test-token')
class EditorialRaceTests(TransactionTestCase):
    setUp = support.WorkflowConcurrencyTests.setUp
    draft = support.WorkflowConcurrencyTests.draft
    pending = support.WorkflowConcurrencyTests.pending
    threaded_post = staticmethod(support.WorkflowConcurrencyTests.threaded_post)

    def test_two_editorial_decisions_append_one_version_and_keep_original(self):
        work = self.pending()
        original = work.current_version
        original_body = copy.deepcopy(original.body)
        original_file = original.main_file.name
        self.division.uses_topics = True
        self.division.save(update_fields=['uses_topics'])
        topic = Topic.objects.create(section=self.section, name='Источники', description='Работа с источниками.')
        barrier = Barrier(2)
        url = reverse('research:decision', args=[work.pk])
        payloads = [{'version_pk':str(original.pk), 'action':'APPROVED', 'confirm':'on',
                     'review_title':title, 'review_topic':topic.pk} for title in ('Уточнённое название А', 'Уточнённое название Б')]
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.threaded_post,self.old_moderator.pk,url,data,barrier) for data in payloads]
            statuses = [future.result(timeout=20) for future in futures]
        self.assertEqual(statuses.count(302),1)
        self.assertTrue(all(status in (200,302,409) for status in statuses),statuses)
        work.refresh_from_db()
        original.refresh_from_db()
        self.assertEqual(work.status,'PUBLISHED')
        self.assertEqual(work.versions.count(),2)
        self.assertEqual(original.title,'Вымышленная история школьной библиотеки')
        self.assertEqual(original.body,original_body)
        self.assertEqual(original.main_file.name,original_file)
        self.assertIsNone(original.topic_id)
        self.assertNotEqual(work.current_version_id,original.pk)
        self.assertEqual(work.published_version_id,work.current_version_id)
        self.assertIn(work.current_version.title,[data['review_title'] for data in payloads])
        self.assertEqual(work.current_version.topic_id,topic.pk)
        self.assertEqual(ModerationDecision.objects.filter(version__work=work).count(),1)
        self.assertEqual(WorkEvent.objects.filter(work=work,action='METADATA_EDITED').count(),1)
        self.assertEqual(WorkEvent.objects.filter(work=work,action='APPROVED').count(),1)
        self.assertEqual(Notification.objects.filter(work=work).count(),1)

    def test_restore_review_and_resubmit_cannot_commit_unresolved_comments(self):
        work = self.pending()
        reviewed_version = work.current_version
        identity = str(uuid4())
        annotated = copy.deepcopy(reviewed_version.body)
        annotated['content'][0]['content'][0].setdefault('marks',[]).append({'type':'comment','attrs':{'id':identity}})
        notes = [{'id':identity,'text':'Уточните вывод.','resolved':False}]
        services.decide_work(self.old_moderator,work.pk,reviewed_version.pk,'CHANGES_REQUESTED',
                             comment='Проверьте выделенный вывод.',confirm=True,annotated_body=annotated,annotations=notes)
        work.refresh_from_db()
        resolved = [dict(item,resolved=True) for item in notes]
        work = services.save_draft(self.student,work.pk,{'body':annotated,'annotations':resolved},work.draft_revision)
        revision = work.draft_revision
        barrier = Barrier(2)

        def perform(action):
            close_old_connections()
            try:
                actor = User.objects.get(pk=self.student.pk)
                barrier.wait(timeout=10)
                try:
                    if action == 'submit':
                        services.submit_work(actor,work.pk,revision,True)
                    else:
                        services.restore_reviewed_document(actor,work.pk,reviewed_version.pk,revision,True)
                    return action,'committed'
                except (ValidationError,Http404):
                    return action,'blocked'
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(perform,['submit','restore']))
        self.assertEqual([state for _,state in results].count('committed'),1,results)
        work.refresh_from_db()
        if work.status == Work.Status.PENDING_REVIEW:
            self.assertEqual(work.versions.count(),2)
            self.assertTrue(all(note['resolved'] for note in work.draft.annotations))
            self.assertFalse(WorkEvent.objects.filter(work=work,action='REVIEW_RESTORED').exists())
        else:
            self.assertEqual(work.status,Work.Status.CHANGES_REQUESTED)
            self.assertEqual(work.versions.count(),1)
            self.assertTrue(any(not note['resolved'] for note in work.draft.annotations))
            self.assertEqual(WorkEvent.objects.filter(work=work,action='SUBMITTED').count(),1)
        self.assertEqual(ModerationDecision.objects.get(version=reviewed_version).annotations,notes)
