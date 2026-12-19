"""Moderator metadata corrections and mandatory completion of anchored notes."""
import copy
import json
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from archive.models import Section, Topic
from . import test_document as support
from .models import Work, WorkDraft, WorkVersion, WorkEvent, ModerationDecision, Notification
from .services import decide_work, save_draft, submit_work
from .test_files import document_bytes


class MetadataAndCompletionTests(TestCase):
    setUp = support.DocumentWorkflowTests.setUp

    def pending(self, attachment=False):
        self.division.uses_topics = True
        self.division.save(update_fields=['uses_topics'])
        self.topic_a = Topic.objects.create(section=self.section,name='Исходная тема',description='Описание')
        self.topic_b = Topic.objects.create(section=self.section,name='Уточнённая тема',description='Описание')
        data = {'division':self.division,'title':'Исходное название автора','abstract':'Неизменяемая аннотация','research_year':2003,'kind':'RESEARCH','section':self.section,'topic':self.topic_a,'keywords':'история','public_author':'','body':support.text_document('Авторский текст для проверки'),'annotations':[]}
        if attachment:
            data['main_file'] = SimpleUploadedFile('Исследование.PDF',document_bytes('pdf'))
        work = save_draft(self.student,None,data)
        # A previous moderator may have classified an existing draft.
        WorkDraft.objects.filter(work=work).update(topic=self.topic_a)
        submit_work(self.student,work.pk,work.draft_revision,True)
        work.refresh_from_db()
        return work

    def return_with_note(self,work):
        identity = str(uuid4())
        body = copy.deepcopy(work.current_version.body)
        body['content'][0]['content'][0]['marks'] = [{'type':'comment','attrs':{'id':identity}}]
        notes = [{'id':identity,'text':'Уточните источник утверждения.','resolved':False}]
        response = self.mod_client.post(reverse('research:decision',args=[work.pk]),{'version_pk':work.current_version_id,'action':'CHANGES_REQUESTED','comment':'Общий комментарий к доработке.','confirm':'on','document_body':json.dumps(body,ensure_ascii=False),'document_comments':json.dumps(notes,ensure_ascii=False)})
        self.assertEqual(response.status_code,302,response.content[:1500])
        work.refresh_from_db()
        return notes

    def resolve_notes(self,work,notes):
        work.refresh_from_db()
        payload = {'title':work.draft.title,'abstract':work.draft.abstract,'kind':work.draft.kind,'research_year':work.draft.research_year,'section':work.draft.section_id,'topic':work.draft.topic_id or '','keywords':work.draft.keywords,'public_author':'','expected_revision':work.draft_revision,'document_body':json.dumps(support.text_document('Исправленный автором текст'),ensure_ascii=False),'document_comments':json.dumps([dict(note,resolved=True) for note in notes],ensure_ascii=False)}
        response = self.client.post(reverse('research:edit',args=[work.pk]),payload)
        self.assertEqual(response.status_code,302,response.content[:1500])
        work.refresh_from_db()

    def test_moderator_title_topic_edit_publishes_new_snapshot_preserving_original(self):
        work = self.pending(attachment=True)
        original = work.current_version
        original_values = (original.title,original.topic_id,original.abstract,original.body,original.main_file.name,original.number)
        response = self.mod_client.post(reverse('research:decision',args=[work.pk]),{'version_pk':original.pk,'action':'APPROVED','confirm':'on','review_title':'Уточнённое модератором название','review_topic':self.topic_b.pk})
        self.assertEqual(response.status_code,302,response.content[:2000])
        work.refresh_from_db()
        original.refresh_from_db()
        self.assertEqual((original.title,original.topic_id,original.abstract,original.body,original.main_file.name,original.number),original_values)
        self.assertEqual(work.versions.count(),2)
        self.assertEqual(work.current_version.number,2)
        self.assertEqual(work.published_version_id,work.current_version_id)
        self.assertEqual(work.published_version.title,'Уточнённое модератором название')
        self.assertEqual(work.published_version.topic_id,self.topic_b.pk)
        self.assertEqual(work.published_version.body,original.body)
        self.assertEqual(work.published_version.main_file.name,original.main_file.name)
        self.assertEqual(work.draft.title,work.published_version.title)
        self.assertEqual(work.draft.topic_id,self.topic_b.pk)
        decision = ModerationDecision.objects.get(version__work=work)
        self.assertEqual(decision.version_id,work.published_version_id)
        self.assertFalse(ModerationDecision.objects.filter(version=original).exists())
        edit_event = WorkEvent.objects.get(work=work,action='METADATA_EDITED')
        self.assertEqual(edit_event.actor_id,self.moderator.pk)
        self.assertIn('Исходное название автора',edit_event.comment)
        public = Client().get(reverse('research:public_detail',args=[work.pk]))
        self.assertContains(public,'Уточнённое модератором название')
        self.assertContains(public,'Уточнённая тема')
        self.assertNotContains(public,'Исходное название автора')
        stale = self.mod_client.post(reverse('research:decision',args=[work.pk]),{'version_pk':original.pk,'action':'APPROVED','confirm':'on','review_title':'Повторная подмена','review_topic':self.topic_a.pk})
        self.assertEqual(stale.status_code,200)
        self.assertEqual(work.versions.count(),2)
        self.assertEqual(WorkEvent.objects.filter(work=work,action='METADATA_EDITED').count(),1)
        self.assertEqual(Notification.objects.filter(work=work).count(),1)
        with self.assertRaises(DatabaseError),transaction.atomic():
            WorkVersion.objects.filter(pk=original.pk).update(title='Обход истории')

    def test_unchanged_metadata_does_not_fork_and_approval_requires_topic(self):
        work = self.pending()
        source = work.current_version
        response = self.mod_client.post(reverse('research:decision',args=[work.pk]),{'version_pk':source.pk,'action':'CHANGES_REQUESTED','comment':'Только общий комментарий.','confirm':'on','review_title':source.title,'review_topic':source.topic_id})
        self.assertEqual(response.status_code,302)
        self.assertEqual(work.versions.count(),1)
        self.assertFalse(WorkEvent.objects.filter(work=work,action='METADATA_EDITED').exists())
        work.refresh_from_db()
        submit_work(self.student,work.pk,work.draft_revision,True)
        work.refresh_from_db()
        response = self.mod_client.post(reverse('research:decision',args=[work.pk]),{'version_pk':work.current_version_id,'action':'APPROVED','confirm':'on','review_title':work.current_version.title,'review_topic':''})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['topic_stage'])
        work.refresh_from_db()
        self.assertIsNone(work.published_version_id)
        self.assertEqual(work.versions.count(), 2)
        self.assertFalse(WorkEvent.objects.filter(work=work, action='METADATA_EDITED').exists())

    def test_wrong_topic_blank_title_and_wrong_role_never_append_metadata_version(self):
        work = self.pending()
        other_category = Section.objects.create(division=self.division,name='Другая категория',description='Описание')
        other_topic = Topic.objects.create(section=other_category,name='Чужая тема',description='Описание')
        for changes in ({'review_title':'   ','review_topic':self.topic_b.pk},{'review_title':'Корректное','review_topic':other_topic.pk}):
            data = {'version_pk':work.current_version_id,'action':'APPROVED','confirm':'on',**changes}
            self.assertEqual(self.mod_client.post(reverse('research:decision',args=[work.pk]),data).status_code,200)
        with self.assertRaises(ValidationError):
            decide_work(self.moderator,work.pk,work.current_version_id,'APPROVED',confirm=True,review_title='Обход формы',review_topic=other_topic)
        self.assertEqual(self.client.post(reverse('research:decision',args=[work.pk]),{'version_pk':work.current_version_id,'action':'APPROVED','confirm':'on','review_title':'Подмена автора','review_topic':self.topic_b.pk}).status_code,404)
        self.assertEqual(work.versions.count(),1)
        self.assertFalse(ModerationDecision.objects.filter(version__work=work).exists())
        self.assertFalse(WorkEvent.objects.filter(work=work,action='METADATA_EDITED').exists())

    def test_metadata_edit_and_inline_review_apply_together_to_new_version(self):
        work = self.pending()
        original = work.current_version
        identity = str(uuid4())
        annotated = copy.deepcopy(original.body)
        annotated['content'][0]['content'][0]['marks'] = [{'type':'comment','attrs':{'id':identity}}]
        notes = [{'id':identity,'text':'Уточните фрагмент.','resolved':False}]
        response = self.mod_client.post(reverse('research:decision',args=[work.pk]),{'version_pk':original.pk,'action':'CHANGES_REQUESTED','comment':'Общий комментарий.','confirm':'on','review_title':'Заголовок для доработки','review_topic':self.topic_b.pk,'document_body':json.dumps(annotated,ensure_ascii=False),'document_comments':json.dumps(notes,ensure_ascii=False)})
        self.assertEqual(response.status_code,302,response.content[:2000])
        work.refresh_from_db()
        decision = ModerationDecision.objects.get(version=work.current_version)
        self.assertEqual(work.current_version.number,2)
        self.assertEqual(work.draft.title,'Заголовок для доработки')
        self.assertEqual(work.draft.topic_id,self.topic_b.pk)
        self.assertEqual(work.draft.annotations,notes)
        self.assertEqual(decision.annotations,notes)
        self.assertEqual(decision.annotated_body,work.draft.body)
        original.refresh_from_db()
        self.assertEqual(original.title,'Исходное название автора')
        self.assertEqual(original.topic_id,self.topic_a.pk)
        self.assertNotIn('marks',original.body['content'][0]['content'][0])

    def test_unresolved_notes_block_http_and_service_submission_without_writes(self):
        work = self.pending()
        notes = self.return_with_note(work)
        versions_before = work.versions.count()
        events_before = work.events.count()
        context = self.client.get(reverse('research:detail',args=[work.pk])).context
        self.assertEqual(context['unresolved_annotations_count'],1)
        self.assertFalse(context['can_submit_revisions'])
        response = self.client.post(reverse('research:submit',args=[work.pk]),{'expected_revision':work.draft_revision,'confirm':'on'})
        self.assertContains(response,'Перед отправкой отметьте выполненными все замечания к фрагментам')
        with self.assertRaises(ValidationError) as caught:
            submit_work(self.student,work.pk,work.draft_revision,True)
        self.assertEqual(caught.exception.code,'unresolved_comments')
        self.assertEqual(work.versions.count(),versions_before)
        self.assertEqual(work.events.count(),events_before)
        work.refresh_from_db()
        self.assertEqual(work.status,'CHANGES_REQUESTED')
        with self.assertRaises(ValidationError):
            save_draft(self.student,work.pk,{'body':support.text_document('Подмена без замечаний'),'annotations':[]},work.draft_revision)
        self.resolve_notes(work,notes)
        self.assertTrue(self.client.get(reverse('research:detail',args=[work.pk])).context['can_submit_revisions'])
        self.assertEqual(self.client.post(reverse('research:submit',args=[work.pk]),{'expected_revision':work.draft_revision,'confirm':'on'}).status_code,302)
        work.refresh_from_db()
        self.assertEqual(work.status,'PENDING_REVIEW')
        self.assertEqual(work.versions.count(),versions_before+1)
        self.assertFalse(ModerationDecision.objects.get(version__work=work).annotations[0]['resolved'])

    def test_restored_review_in_recalled_draft_blocks_submission_again(self):
        work = self.pending()
        notes = self.return_with_note(work)
        reviewed_version = work.current_version_id
        self.resolve_notes(work,notes)
        submit_work(self.student,work.pk,work.draft_revision,True)
        work.refresh_from_db()
        self.assertEqual(self.client.post(reverse('research:recall',args=[work.pk]),{'expected_version':work.current_version_id,'confirm':'on'}).status_code,302)
        work.refresh_from_db()
        self.assertEqual(work.status,'DRAFT')
        restore = self.client.post(reverse('research:restore_review',args=[work.pk,reviewed_version]),{'expected_revision':work.draft_revision,'confirm':'on'})
        self.assertEqual(restore.status_code,302)
        work.refresh_from_db()
        versions_before,events_before = work.versions.count(),work.events.count()
        self.assertFalse(work.draft.annotations[0]['resolved'])
        response = self.client.post(reverse('research:submit',args=[work.pk]),{'expected_revision':work.draft_revision,'confirm':'on'})
        self.assertContains(response,'Осталось: 1')
        self.assertEqual(work.versions.count(),versions_before)
        self.assertEqual(work.events.count(),events_before)
