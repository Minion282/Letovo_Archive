"""Expanded editorial permissions, immutable revisions and field-review guards."""
import copy
import json
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from archive.models import Division, Section, Topic
from . import test_document as support
from .models import Work, WorkDraft, ModerationDecision, WorkEvent
from .services import save_draft, submit_work, decide_work, change_visibility
from .test_files import document_bytes


class ExpandedWorkflowTests(TestCase):
    setUp = support.DocumentWorkflowTests.setUp

    def draft(self, *, material=False, with_file=False):
        values = dict(division=self.division,title='Исходное название',abstract='Исходная аннотация',keywords='история',kind='MATERIAL' if material else 'RESEARCH',research_year=2005,section=self.section,topic=None,public_author='',body={} if material else support.text_document('Исходный текст исследования'),annotations=[])
        if with_file:
            values['main_file']=SimpleUploadedFile('Основной.PDF',document_bytes('pdf'))
        return save_draft(self.student,None,values)

    def pending(self, **kwargs):
        work=self.draft(**kwargs);submit_work(self.student,work.pk,work.draft_revision,True);work.refresh_from_db();return work

    def payload(self, work, **changes):
        work.refresh_from_db();draft=WorkDraft.objects.get(work=work)
        values=dict(title=draft.title,abstract=draft.abstract,keywords=draft.keywords,kind=draft.kind,research_year=draft.research_year,section=draft.section_id,topic=draft.topic_id or '',public_author='',expected_revision=work.draft_revision,document_body=json.dumps(draft.body),document_comments=json.dumps(draft.annotations),metadata_comments=json.dumps(draft.metadata_comments),attachments=json.dumps(draft.attachments),cover_image=str(draft.cover_image_id or ''))
        values.update(changes);return values

    def test_moderator_changes_all_metadata_in_one_new_snapshot(self):
        self.division.uses_topics = True
        self.division.save(update_fields=['uses_topics'])
        work=self.pending(with_file=True);source=work.current_version;original={name:copy.deepcopy(getattr(source,name)) for name in ('title','abstract','kind','research_year','section_id','topic_id','keywords','body','attachments')}
        category=Section.objects.create(division=self.division,name='Обществознание',description='Описание категории')
        topic=Topic.objects.create(section=category,name='Методы',description='Описание темы')
        data=dict(review_title='Уточнённое название',review_abstract='Уточнённая аннотация',review_kind='MATERIAL',review_research_year=1997,review_section=category.pk,review_topic=topic.pk,review_keywords='архив, источник',version_pk=source.pk,action='APPROVED',confirm='on')
        response=self.mod_client.post(reverse('research:decision',args=[work.pk]),data)
        self.assertEqual(response.status_code,302,response.content[:1500]);work.refresh_from_db();source.refresh_from_db()
        self.assertEqual({name:getattr(source,name) for name in original},original)
        current=work.published_version
        self.assertEqual((current.title,current.abstract,current.kind,current.research_year,current.section_id,current.topic_id,current.keywords),('Уточнённое название','Уточнённая аннотация','MATERIAL',1997,category.pk,topic.pk,'архив, источник'))
        self.assertEqual(current.body,source.body);self.assertEqual(current.main_file.name,source.main_file.name)
        self.assertEqual(work.versions.count(),2);self.assertEqual(work.events.filter(action='METADATA_EDITED').count(),1)
        self.assertEqual(ModerationDecision.objects.get(version=current).action,'APPROVED')
        public=self.client.get(reverse('research:public_detail',args=[work.pk]));self.assertContains(public,'Уточнённая аннотация');self.assertNotContains(public,'Исходный текст исследования')

    def test_field_and_supplement_comments_are_preserved_and_block_submission(self):
        work=self.pending(with_file=True)
        from .assets_models import WorkAttachment
        asset=WorkAttachment(work=work,file=SimpleUploadedFile('Источник.pdf',document_bytes('pdf')),original_name='Источник.pdf',mime_type='application/pdf',size=len(document_bytes('pdf')));asset.save()
        # Include this uploaded asset through a curator revision of the pending work.
        save_draft(self.curator,work.pk,{'attachments':[str(asset.pk)]},work.draft_revision,commit_curator=True);work.refresh_from_db()
        source=work.current_version
        notes=[{'id':str(uuid4()),'field':field,'text':text,'resolved':False} for field,text in [('title','Уточнить название'),('abstract','Уточнить аннотацию'),('attachment:'+str(asset.pk),'Дополнить источник')]]
        decide_work(self.moderator,work.pk,source.pk,'CHANGES_REQUESTED',comment='Исправьте замечания к полям и файлам.',confirm=True,metadata_comments=notes)
        work.refresh_from_db();self.assertEqual(work.draft.metadata_comments,notes)
        before=work.versions.count()
        response=self.client.post(reverse('research:submit',args=[work.pk]),{'expected_revision':work.draft_revision,'confirm':'on'})
        self.assertEqual(response.status_code,200);self.assertEqual(work.versions.count(),before)
        changed=copy.deepcopy(notes);changed[0]['text']='Подмена'
        with self.assertRaises(ValidationError):save_draft(self.student,work.pk,{'metadata_comments':changed},work.draft_revision)
        with self.assertRaises(ValidationError):save_draft(self.student,work.pk,{'metadata_comments':notes[1:]},work.draft_revision)
        resolved=[dict(note,resolved=True) for note in notes]
        save_draft(self.student,work.pk,{'metadata_comments':resolved},work.draft_revision);work.refresh_from_db()
        submit_work(self.student,work.pk,work.draft_revision,True);work.refresh_from_db()
        self.assertEqual(work.status,'PENDING_REVIEW');self.assertEqual(work.versions.count(),before+1)
        self.assertEqual(ModerationDecision.objects.get(version=source).metadata_comments,notes)

    def test_curator_autosaves_working_draft_then_commits_published_revision(self):
        work=self.pending(with_file=True);decide_work(self.moderator,work.pk,work.current_version_id,'APPROVED',confirm=True);work.refresh_from_db()
        source=work.published_version;original_body=copy.deepcopy(source.body)
        save_draft(self.curator,work.pk,{'title':'Рабочая редакция','body':support.text_document('Новый текст куратора')},work.draft_revision)
        work.refresh_from_db();self.assertEqual(work.published_version_id,source.pk);self.assertEqual(work.versions.count(),1)
        save_draft(self.curator,work.pk,{'abstract':'Новая аннотация куратора'},work.draft_revision,commit_curator=True)
        work.refresh_from_db();source.refresh_from_db()
        self.assertEqual(work.status,'PUBLISHED');self.assertEqual(work.versions.count(),2)
        self.assertEqual(work.published_version.title,'Рабочая редакция');self.assertEqual(work.published_version.abstract,'Новая аннотация куратора')
        self.assertEqual(source.body,original_body);self.assertEqual(source.title,'Исходное название')
        self.assertEqual(work.events.filter(action='CURATOR_EDITED').count(),1)
        with self.assertRaises(ValidationError):save_draft(self.curator,work.pk,{'title':'Устаревшая вкладка'},work.draft_revision-1,commit_curator=True)
        self.assertEqual(work.versions.count(),2)

    def test_curator_edits_archived_division_category_and_topic_but_student_cannot(self):
        work=self.pending();topic=Topic.objects.create(section=self.section,name='Архивная тема',description='Описание')
        # A submitted snapshot without this topic is enough to test archived category preservation.
        decide_work(self.moderator,work.pk,work.current_version_id,'REJECTED',comment='Причина',confirm=True);work.refresh_from_db()
        Division.objects.filter(pk=self.division.pk).update(is_active=False)
        Section.objects.filter(pk=self.section.pk).update(is_active=False,is_deleted=True)
        self.assertEqual(self.curator_client.get(reverse('research:edit',args=[work.pk])).status_code,200)
        response=self.curator_client.post(reverse('research:edit',args=[work.pk]),self.payload(work,title='Исправление архивной работы'))
        self.assertEqual(response.status_code,302,response.content[:2000]);work.refresh_from_db()
        self.assertEqual(work.current_version.title,'Исправление архивной работы');self.assertEqual(work.status,'REJECTED')
        self.assertEqual(self.client.get(reverse('research:edit',args=[work.pk])).status_code,404)

    def test_material_requires_file_and_hides_research_text_but_preserves_it_on_switch(self):
        work=self.draft(material=True)
        page=self.client.get(reverse('research:edit',args=[work.pk]));self.assertTrue(page.context['is_material'])
        with self.assertRaises(ValidationError):submit_work(self.student,work.pk,work.draft_revision,True)
        save_draft(self.student,work.pk,{'main_file':SimpleUploadedFile('Материал.pdf',document_bytes('pdf'))},work.draft_revision)
        work.refresh_from_db();submit_work(self.student,work.pk,work.draft_revision,True);work.refresh_from_db()
        self.assertEqual(work.current_version.kind,'MATERIAL');self.assertFalse(work.current_version.body.get('content'))
        decide_work(self.moderator,work.pk,work.current_version_id,'CHANGES_REQUESTED',comment='Добавьте исследовательский текст.',confirm=True,review_data={'kind':'RESEARCH'})
        work.refresh_from_db();self.assertEqual(work.draft.kind,'RESEARCH')
        with self.assertRaises(ValidationError):submit_work(self.student,work.pk,work.draft_revision,True)
        save_draft(self.student,work.pk,{'body':support.text_document('Теперь исследование')},work.draft_revision);work.refresh_from_db()
        submit_work(self.student,work.pk,work.draft_revision,True);work.refresh_from_db();self.assertEqual(work.current_version.kind,'RESEARCH')

    def test_approval_cannot_convert_file_only_material_into_empty_research(self):
        work=self.pending(material=True,with_file=True)
        source=work.current_version
        revision=work.draft_revision
        original_title=work.draft.title
        with self.assertRaises(ValidationError):
            decide_work(self.moderator,work.pk,source.pk,'APPROVED',confirm=True,review_data={'kind':'RESEARCH','title':'Недопустимая пустая редакция'})
        work.refresh_from_db()
        self.assertEqual(work.status,'PENDING_REVIEW')
        self.assertEqual(work.current_version_id,source.pk)
        self.assertEqual(work.draft_revision,revision)
        self.assertEqual(work.versions.count(),1)
        self.assertFalse(ModerationDecision.objects.filter(version__work=work).exists())
        self.assertFalse(work.events.filter(action='METADATA_EDITED').exists())
        self.assertEqual(work.draft.kind,'MATERIAL')
        self.assertEqual(work.draft.title,original_title)
        response=self.mod_client.post(reverse('research:decision',args=[work.pk]),{'version_pk':source.pk,'action':'APPROVED','confirm':'on','review_kind':'RESEARCH'})
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Для публикации исследования требуется основной текст')
        work.refresh_from_db()
        self.assertEqual(work.current_version_id,source.pk)
        self.assertEqual(work.versions.count(),1)

    def test_assigned_moderator_topics_are_scoped_to_pending_work(self):
        self.division.uses_topics = True
        self.division.save(update_fields=['uses_topics'])
        work=self.pending();topic=Topic.objects.create(section=self.section,name='Допустимая тема',description='Описание')
        url=reverse('research:topics')
        self.assertEqual(self.mod_client.get(url,{'section':self.section.pk}).status_code,403)
        response=self.mod_client.get(url,{'section':self.section.pk,'work':work.pk});self.assertEqual(response.status_code,200);self.assertEqual(response.json()['topics'][0]['id'],topic.pk)
        foreign=save_draft(self.other,None,{'division':self.division,'body':support.text_document()})
        self.assertEqual(self.mod_client.get(url,{'section':self.section.pk,'work':foreign.pk}).status_code,404)
        decide_work(self.moderator,work.pk,work.current_version_id,'APPROVED',confirm=True,review_topic=topic)
        self.assertEqual(self.mod_client.get(url,{'section':self.section.pk,'work':work.pk}).status_code,404)

    def test_division_without_topics_clears_hidden_field_and_rejects_crafted_topic(self):
        work=self.draft();topic=Topic.objects.create(section=self.section,name='Прежняя тема',description='Описание')
        Division.objects.filter(pk=self.division.pk).update(uses_topics=False);work.refresh_from_db()
        response=self.client.post(reverse('research:edit',args=[work.pk]),self.payload(work,topic=topic.pk))
        self.assertEqual(response.status_code,302,response.content[:1000]);work.refresh_from_db();self.assertIsNone(work.draft.topic_id)
        save_draft(self.student,work.pk,{'topic':topic},work.draft_revision)
        self.assertIsNone(WorkDraft.objects.get(work=work).topic_id)
        self.assertEqual(self.client.get(reverse('research:topics'),{'section':self.section.pk,'work':work.pk}).json()['topics'],[])

    def test_visibility_forms_and_withdrawn_tabs_have_distinct_semantics(self):
        work=self.pending();decide_work(self.moderator,work.pk,work.current_version_id,'APPROVED',confirm=True);work.refresh_from_db()
        url=reverse('research:visibility',args=[work.pk]);page=self.curator_client.get(url)
        self.assertEqual(page.context['form'].fields['reason'].label,'Причина снятия')
        self.assertFalse(self.curator_client.post(url,{'action':'withdraw','expected_status':'PUBLISHED','confirm':'on'}).status_code==302)
        change_visibility(self.curator,work.pk,'PUBLISHED','withdraw',reason='Неактуально',confirm=True)
        page=self.curator_client.get(url);self.assertEqual(page.context['form'].fields['reason'].label,'Комментарий к восстановлению (необязательно)')
        dashboard=self.client.get(reverse('research:index'),{'view':'withdrawn'});self.assertContains(dashboard,'Снято с публикации');self.assertContains(dashboard,work.current_version.title)
        response=self.curator_client.post(url,{'action':'restore','expected_status':'WITHDRAWN','confirm':'on'})
        self.assertEqual(response.status_code,302);work.refresh_from_db();self.assertEqual(work.status,'PUBLISHED')
