"""Regressions for editor schema defaults and transparent, revision-safe saving."""
import copy
import json
from pathlib import Path
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from archive.models import Division
from .document import clean_document, render_document, validate_review
from .models import Work, WorkDraft, WorkImage
from . import test_document as document_support

image_bytes = document_support.image_bytes
text_document = document_support.text_document


def formatted_document():
    return {'type':'doc','content':[
        {'type':'heading','attrs':{'level':2,'textAlign':'center','lineHeight':'1.15'},'content':[
            {'type':'text','marks':[{'type':'textStyle','attrs':{'fontFamily':'Georgia','fontSize':24,'color':'#245C4C'}}],'text':'Исследовательский вопрос'}]},
        {'type':'orderedList','attrs':{'start':1,'type':None},'content':[
            {'type':'listItem','content':[{'type':'paragraph','attrs':{'textAlign':None,'lineHeight':None},'content':[{'type':'text','text':'Первый аргумент'}]}]},
            {'type':'listItem','content':[{'type':'paragraph','attrs':{'textAlign':'justify','lineHeight':'1.5'},'content':[{'type':'text','marks':[{'type':'textStyle','attrs':{'fontFamily':'Courier New','fontSize':14,'color':None}}],'text':'Второй аргумент'}]}]},
        ]},
        {'type':'blockquote','content':[{'type':'paragraph','attrs':{'textAlign':'left','lineHeight':'2'},'content':[{'type':'text','marks':[{'type':'italic'}],'text':'Цитата из вымышленного источника.'}]}]},
    ]}


class TypographySchemaTests(SimpleTestCase):
    def test_ordered_list_default_type_and_new_typography_round_trip(self):
        body = clean_document(formatted_document())
        self.assertEqual(body,clean_document(body))
        self.assertEqual(body['content'][1]['attrs'],{'start':1})
        html = str(render_document(body))
        self.assertRegex(html, r'<ol\b[^>]*\bstart="1"[^>]*>')
        for fragment in ('font-georgia','font-courier','font-size:24px','color:#245c4c','line-height:1.5;','<blockquote>'):
            self.assertIn(fragment,html)
        self.assertNotIn('None',html)

    def test_styles_remain_a_precise_whitelist(self):
        invalid = [
            {'type':'textStyle','attrs':{'fontFamily':'Arial; background:url(https://example.invalid)'}},
            {'type':'textStyle','attrs':{'fontSize':'14px;color:red'}},
            {'type':'textStyle','attrs':{'fontSize':500}},
            {'type':'textStyle','attrs':{'color':'url(javascript:bad)'}},
            {'type':'textStyle','attrs':{'backgroundColor':'#ff0000'}},
        ]
        for mark in invalid:
            with self.subTest(mark=mark),self.assertRaises(ValidationError):
                clean_document(text_document('Текст',[mark]))
        for attrs in ({'lineHeight':'2;position:fixed'},{'style':'color:red'},{'textAlign':['center']}):
            with self.subTest(attrs=attrs),self.assertRaises(ValidationError):
                clean_document({'type':'doc','content':[{'type':'paragraph','attrs':attrs}]})

    def test_review_preserves_styles_and_rejects_formatting_changes(self):
        source = formatted_document()
        comment_id = str(uuid4())
        reviewed = copy.deepcopy(source)
        reviewed['content'][0]['content'][0]['marks'].append({'type':'comment','attrs':{'id':comment_id}})
        notes = [{'id':comment_id,'text':'Уточните формулировку.','resolved':False}]
        validate_review(reviewed,notes,source)
        reviewed['content'][0]['content'][0]['marks'][0]['attrs']['fontSize'] = 28
        with self.assertRaises(ValidationError):
            validate_review(reviewed,notes,source)


class TransparentEditorHttpTests(TestCase):
    setUp = document_support.DocumentWorkflowTests.setUp

    def prepare(self, token=None):
        token = token or uuid4()
        response = self.client.post(reverse('research:prepare_document'),{'token':str(token),'division':self.division.pk})
        self.assertIn(response.status_code,(200,201),response.content[:1500])
        return response,Work.objects.get(pk=response.json()['work_id'])

    def payload(self, work, body=None, **overrides):
        values = {'title':'Текст и списки','abstract':'Вымышленная аннотация','kind':'RESEARCH','research_year':timezone.localdate().year,'section':self.section.pk,'keywords':'история, источники','public_author':'','expected_revision':work.draft_revision,'document_body':json.dumps(body or formatted_document(),ensure_ascii=False),'document_comments':'[]'}
        values.update(overrides)
        return values

    def test_new_page_is_read_only_then_initialization_is_idempotent(self):
        self.assertEqual(self.client.get(reverse('research:new')).status_code,200)
        self.assertFalse(Work.objects.exists())
        token = uuid4()
        response,work = self.prepare(token)
        self.assertEqual(response.status_code,201)
        self.assertEqual(work.pk,token)
        self.assertEqual(work.draft_revision,1)
        self.assertEqual(WorkDraft.objects.filter(work=work).count(),1)
        self.assertFalse(work.current_version_id)
        duplicate,same_work = self.prepare(token)
        self.assertEqual(duplicate.status_code,200)
        self.assertEqual(same_work.pk,work.pk)
        self.assertEqual(Work.objects.count(),1)
        self.assertEqual(same_work.draft_revision,1)
        self.assertEqual(self.client.get(reverse('research:prepare_document')).status_code,405)
        for name in ('edit_url','upload_url','autosave_url','work_id','revision'):
            self.assertIn(name,response.json())

    def test_first_image_and_autosave_work_without_a_manual_prepare_step(self):
        response,work = self.prepare()
        image = self.client.post(response.json()['upload_url'],{'image':SimpleUploadedFile('Картинка.PNG',image_bytes())})
        self.assertEqual(image.status_code,201)
        image_attrs = dict(image.json(),width=240,float='left',commentIds=[])
        body = formatted_document()
        body['content'].append({'type':'paragraph','attrs':{'textAlign':None,'lineHeight':'1.5'},'content':[{'type':'image','attrs':image_attrs},{'type':'text','text':'Текст рядом с изображением.'}]})
        response = self.client.post(reverse('research:autosave',args=[work.pk]),self.payload(work,body))
        self.assertEqual(response.status_code,200,response.content[:2000])
        self.assertEqual(response.json()['saved'],'text_and_metadata')
        work.refresh_from_db()
        self.assertEqual(work.draft.title,'Текст и списки')
        self.assertEqual(work.draft_revision,2)
        self.assertFalse(work.draft.main_file)
        html = str(render_document(work.draft.body,work))
        self.assertIn('float-left',html)
        self.assertIn('width:240px',html)
        self.assertIn('Текст рядом с изображением.',html)
        rendered = self.client.get(reverse('research:detail',args=[work.pk]))
        self.assertContains(rendered,'font-georgia')
        self.assertContains(rendered,'Текст рядом с изображением.')

    def test_actual_browser_payload_survives_draft_round_trip(self):
        # Captured from the real toolbar, including Tiptap's nullable defaults.
        body = json.loads((Path(__file__).with_name('fixtures') / 'browser_document_v13.json').read_text())['body']
        response, work = self.prepare()
        uploaded = self.client.post(response.json()['upload_url'], {'image':SimpleUploadedFile('inline.png',image_bytes())})
        self.assertEqual(uploaded.status_code,201)
        def bind_images(node):
            if node.get('type') == 'image':
                node['attrs'].update(uploaded.json())
            for child in node.get('content',[]):
                bind_images(child)
        bind_images(body)
        saved = self.client.post(reverse('research:autosave',args=[work.pk]),self.payload(work,body))
        self.assertEqual(saved.status_code,200,saved.content[:2000])
        work.refresh_from_db()
        self.assertEqual(work.draft.body,clean_document(body,work=work,annotations=[]))
        html = str(render_document(work.draft.body,work))
        self.assertRegex(html, r'<ol\b[^>]*\bstart="1"[^>]*>')
        for fragment in ('<em>','font-georgia','font-size:18px','<blockquote>','float-left','width:300px'):
            self.assertIn(fragment,html)

    def test_autosave_allows_partial_metadata_and_ignores_selected_attachment(self):
        _,work = self.prepare()
        payload = self.payload(work,title='',abstract='',section='',keywords='',main_file=SimpleUploadedFile('pending.pdf',b'not uploaded'))
        response = self.client.post(reverse('research:autosave',args=[work.pk]),payload)
        self.assertEqual(response.status_code,200,response.content[:2000])
        work.refresh_from_db()
        self.assertFalse(work.draft.main_file)
        self.assertEqual(work.draft.title,'')
        self.assertTrue(work.draft.body)

    def test_stale_autosave_cannot_overwrite_another_save(self):
        _,work = self.prepare()
        first = self.payload(work,title='Первое сохранение')
        response = self.client.post(reverse('research:autosave',args=[work.pk]),first)
        self.assertEqual(response.status_code,200)
        stale = self.client.post(reverse('research:autosave',args=[work.pk]),dict(first,title='Старая вкладка'))
        self.assertEqual(stale.status_code,409,stale.content[:2000])
        work.refresh_from_db()
        self.assertEqual(stale.json()['revision'],work.draft_revision)
        self.assertEqual(work.draft.title,'Первое сохранение')
        self.assertEqual(work.draft_revision,2)

    def test_invalid_autosave_preserves_last_accepted_document_and_metadata(self):
        _,work = self.prepare()
        self.assertEqual(self.client.post(reverse('research:autosave',args=[work.pk]),self.payload(work)).status_code,200)
        work.refresh_from_db()
        before = work.draft.body
        response = self.client.post(reverse('research:autosave',args=[work.pk]),self.payload(work,public_author='Не подтверждено',document_body=json.dumps(text_document('Ещё не сохранён'))))
        self.assertEqual(response.status_code,400)
        self.assertIn('public_author_consent',response.json()['errors'])
        self.assertEqual(WorkDraft.objects.get(work=work).body,before)
        response = self.client.post(reverse('research:autosave',args=[work.pk]),self.payload(work,research_year=1899))
        self.assertEqual(response.status_code,400)
        self.assertIn('research_year',response.json()['errors'])

    def test_prepare_and_autosave_scope_csrf_and_active_account(self):
        token = uuid4()
        _,work = self.prepare(token)
        foreign = self.other_client.post(reverse('research:prepare_document'),{'token':token,'division':self.division.pk})
        self.assertEqual(foreign.status_code,404)
        self.assertEqual(self.other_client.post(reverse('research:autosave',args=[work.pk]),self.payload(work)).status_code,404)
        self.assertEqual(self.mod_client.post(reverse('research:prepare_document'),{'token':uuid4(),'division':self.division.pk}).status_code,403)
        self.assertEqual(Client().post(reverse('research:prepare_document'),{'token':uuid4(),'division':self.division.pk}).status_code,403)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.student)
        self.assertEqual(csrf.post(reverse('research:prepare_document'),{'token':uuid4(),'division':self.division.pk}).status_code,403)
        self.assertEqual(csrf.post(reverse('research:autosave',args=[work.pk]),self.payload(work)).status_code,403)
        foreign_division = Division.objects.create(name='Чужой раздел',description='Нет членства')
        denied = self.client.post(reverse('research:prepare_document'),{'token':uuid4(),'division':foreign_division.pk})
        self.assertEqual(denied.status_code,400)
        self.student.is_active = False
        self.student.save(update_fields=['is_active'])
        self.assertEqual(self.client.post(reverse('research:autosave',args=[work.pk]),self.payload(work)).status_code,403)
        self.assertEqual(Work.objects.count(),1)
