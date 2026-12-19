"""New-field comment policy, immutable reports and legacy correction compatibility."""
import copy,json
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from . import test_document as support
from . import test_workflow_v16 as workflow
from .forms import DecisionForm
from .review_fields import clean_metadata_comments,clean_new_metadata_comments,correction_metadata_comments
from .review_changes import attach_review_changes
from .services import decide_work,save_draft
from .models import ModerationDecision,WorkEvent

class ReviewFields185Tests(TestCase):
    setUp=support.DocumentWorkflowTests.setUp
    draft=workflow.ExpandedWorkflowTests.draft
    pending=workflow.ExpandedWorkflowTests.pending
    def note(self,field):return {'id':str(uuid4()),'field':field,'text':'Нужно исправить','resolved':False}
    def test_new_policy_keeps_only_title_abstract_and_current_supplements(self):
        for field in ['kind','research_year','section','topic','keywords','main_file']:
            note=self.note(field)
            self.assertEqual(clean_metadata_comments([note]),[note])
            with self.assertRaises(ValidationError):clean_new_metadata_comments([note])
        for field in ['title','abstract']:self.assertEqual(clean_new_metadata_comments([self.note(field)])[0]['field'],field)
    def test_form_preserves_all_editor_fields_and_rejects_hidden_and_unknown_comments(self):
        work=self.pending();form=DecisionForm(work=work)
        for field in ['title','abstract','kind','research_year','section','topic','keywords']:self.assertIn('review_'+field,form.fields)
        for field in ['kind','research_year','section','topic','keywords','main_file']:self.assertNotIn(DecisionForm.comment_field_name(field),form.fields)
        data={'version_pk':work.current_version_id,'action':'CHANGES_REQUESTED','comment':'Вернуть','confirm':'on','metadata_comments':json.dumps([self.note('keywords')])}
        self.assertFalse(DecisionForm(data,work=work).is_valid())
        data['metadata_comments']='[]';data['field_comment_main_file']='Нельзя новый';f=DecisionForm(data,work=work);self.assertFalse(f.is_valid());self.assertTrue(f.non_field_errors())
    def test_service_rejects_new_disallowed_comment_and_does_not_mutate_work(self):
        work=self.pending();old=work.current_version_id
        with self.assertRaises(ValidationError):decide_work(self.moderator,work.pk,old,'CHANGES_REQUESTED',comment='Исправить',confirm=True,metadata_comments=[self.note('main_file')])
        work.refresh_from_db();self.assertEqual(work.status,'PENDING_REVIEW');self.assertFalse(ModerationDecision.objects.filter(version_id=old).exists())
    def test_legacy_comment_correction_resolution_preserves_review(self):
        old=[self.note('keywords'),self.note('main_file')];new=[dict(n,resolved=True) for n in old]
        self.assertEqual(correction_metadata_comments(old,new),new)
        changed=copy.deepcopy(new);changed[0]['text']='Подмена'
        with self.assertRaises(ValidationError):correction_metadata_comments(old,changed)
    def test_all_changed_fields_are_reported_only_privately_and_source_stays_immutable(self):
        self.division.uses_topics = True
        self.division.save(update_fields=['uses_topics'])
        work=self.pending(with_file=True);source=work.current_version
        from archive.models import Section,Topic
        section=Section.objects.create(division=self.division,name='Новая категория',description='Описание')
        topic=Topic.objects.create(section=section,name='Новая тема',description='Описание')
        changes={'title':'Новое название','abstract':'Новая аннотация','kind':'MATERIAL','research_year':2001,'section':section,'topic':topic,'keywords':'архив, материал'}
        decide_work(self.moderator,work.pk,source.pk,'CHANGES_REQUESTED',comment='Исправления',confirm=True,review_data=changes)
        work.refresh_from_db();source.refresh_from_db();self.assertEqual(source.title,'Исходное название')
        versions=list(work.versions.select_related('section','topic','decision'));reports=attach_review_changes(versions,list(work.events.select_related('actor')))
        self.assertEqual(len(reports),1);self.assertEqual({row['field'] for row in reports[0]['rows']},set(changes))
        response=self.client.get(reverse('research:detail',args=[work.pk]));self.assertContains(response,'Изменения при проверке');self.assertContains(response,'Исходная аннотация');self.assertContains(response,'Новая аннотация')
        self.assertEqual(self.other_client.get(reverse('research:detail',args=[work.pk])).status_code,404)
        # A normal author version with differing values is never called a review edit.
        self.assertEqual(attach_review_changes(versions,[]),[])
