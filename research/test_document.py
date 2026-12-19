"""Canonical rich documents, private images and immutable correction workflow."""
import copy
import io
import json
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image, PngImagePlugin

from accounts.models import User, Membership
from archive.models import ArchiveSettings, Bootstrap, Division, Section
from .document import clean_document, clean_annotations, document_image_ids, has_document_content, render_document, strip_comments, validate_review
from .image_uploads import clean_image
from .models import Work, WorkDraft, WorkImage, ModerationDecision


def text_document(text='Исследовательский текст', marks=None):
    node = {'type':'text', 'text':text}
    if marks:
        node['marks'] = marks
    return {'type':'doc', 'content':[{'type':'paragraph', 'content':[node]}]}


def image_bytes(format_name='PNG', size=(40,30), metadata=False):
    image = Image.new('RGB', size, color='navy')
    result = io.BytesIO()
    kwargs = {}
    if metadata and format_name == 'PNG':
        info = PngImagePlugin.PngInfo()
        info.add_text('private-school-note', 'Must be stripped')
        kwargs['pnginfo'] = info
    image.save(result, format=format_name, **kwargs)
    return result.getvalue()


class CanonicalDocumentTests(SimpleTestCase):
    def test_formatted_document_is_generated_and_escaped(self):
        source = text_document('<script>alert(1)</script>', [{'type':'bold'}, {'type':'italic'}])
        body = clean_document(source)
        html = str(render_document(body))
        self.assertIn('<strong><em>', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('<script>', html)
        self.assertTrue(has_document_content(body))
        self.assertFalse(has_document_content(clean_document({})))

    def test_unknown_nodes_attrs_protocols_controls_and_resource_limits_rejected(self):
        bad = [
            {'type':'doc','content':[{'type':'script','text':'bad'}]},
            {'type':['doc']},
            text_document('x', [{'type':['bold']}]),
            {'type':'doc','content':[{'type':'paragraph','attrs':{'textAlign':['left']}}]},
            {'type':'doc','content':[{'type':'paragraph','attrs':{'onclick':'bad'}}]},
            text_document('x', [{'type':'link','attrs':{'href':'javascript:alert(1)'}}]),
            text_document('x', [{'type':'link','attrs':{'href':'http://[broken'}}]),
            text_document('hello\x00world'),
            text_document('x' * 200001),
        ]
        for value in bad:
            with self.subTest(value=str(value)[:90]), self.assertRaises(ValidationError):
                clean_document(value)
        nested = {'type':'paragraph', 'content':[]}
        for _ in range(30):
            nested = {'type':'blockquote', 'content':[nested]}
        with self.assertRaises(ValidationError):
            clean_document({'type':'doc','content':[nested]})

    def test_annotations_allow_split_text_and_overlaps_but_not_content_edits(self):
        first, second = str(uuid4()), str(uuid4())
        source = text_document('Исследовательский текст')
        annotated = {'type':'doc','content':[{'type':'paragraph','content':[
            {'type':'text','text':'Исследовательский '},
            {'type':'text','text':'текст','marks':[{'type':'comment','attrs':{'id':first}}, {'type':'comment','attrs':{'id':second}}]},
        ]}]}
        notes = [{'id':first,'text':'Добавьте источник.','resolved':False}, {'id':second,'text':'Уточните термин.','resolved':False}]
        body, comments = validate_review(annotated, notes, source)
        self.assertEqual(strip_comments(body), clean_document(source))
        self.assertEqual(len(comments), 2)
        forged = copy.deepcopy(annotated)
        forged['content'][0]['content'][0]['text'] = 'Подмена '
        with self.assertRaises(ValidationError):
            validate_review(forged, notes, source)
        with self.assertRaises(ValidationError):
            validate_review(source, notes, source)
        with self.assertRaises(ValidationError):
            validate_review(annotated, [dict(item, resolved=True) for item in notes], source)

    def test_resolved_comment_removes_highlight_and_duplicate_notes_rejected(self):
        identity = str(uuid4())
        body = text_document('Текст', [{'type':'comment','attrs':{'id':identity}}])
        notes = [{'id':identity,'text':'Замечание','resolved':True}]
        cleaned = clean_document(body, annotations=notes)
        self.assertEqual(cleaned, text_document('Текст'))
        with self.assertRaises(ValidationError):
            clean_annotations(notes + notes)
        with self.assertRaises(ValidationError):
            clean_annotations([{'id':identity,'text':'  '}])

    def test_inline_image_validation_reencodes_strips_metadata_and_bounds(self):
        for format_name in ('JPEG','PNG','WEBP'):
            upload = SimpleUploadedFile('Вымышленное изображение.' + format_name.lower(), image_bytes(format_name, metadata=True), content_type='application/octet-stream')
            result = clean_image(upload)
            self.assertEqual(upload.tell(), 0)
            self.assertEqual((result['width'],result['height']), (40,30))
            with Image.open(result['content']) as image:
                self.assertNotIn('private-school-note', image.info)
                self.assertIn(image.format, ('JPEG','PNG'))
        for data in (b'<svg onload="bad"/>', b'', image_bytes(size=(6001,1))):
            with self.assertRaises(ValidationError):
                clean_image(SimpleUploadedFile('unsafe.png', data))
        with override_settings(MAX_INLINE_IMAGE_BYTES=10), self.assertRaises(ValidationError):
            clean_image(SimpleUploadedFile('big.png', image_bytes()))


class DocumentWorkflowTests(TestCase):
    def setUp(self):
        self.media = TemporaryDirectory(prefix='ivr-document-')
        self.addCleanup(self.media.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=self.media.name))
        Bootstrap.objects.get_or_create(pk=1)
        self.curator = User.objects.create_user('curator@document.test','DocumentPass7!',full_name='Вымышленный куратор',role='CURATOR')
        self.moderator = User.objects.create_user('moderator@document.test','DocumentPass7!',full_name='Вымышленный модератор',role='MODERATOR')
        self.student = User.objects.create_user('student@document.test','DocumentPass7!',full_name='Вымышленный ученик',school_class='10А')
        self.other = User.objects.create_user('other@document.test','DocumentPass7!',full_name='Другой ученик',school_class='11А')
        ArchiveSettings.objects.create(name='Архив документов',description='Локальные тесты',organization='Вымышленная школа',about='Тестовый архив')
        self.division = Division.objects.create(name='Социальные науки',description='Описание раздела', uses_topics=False)
        Membership.objects.create(user=self.moderator,division=self.division,moderator_status='APPROVED')
        Membership.objects.create(user=self.student,division=self.division,assigned_moderator=self.moderator)
        Membership.objects.create(user=self.other,division=self.division)
        self.section = Section.objects.create(name='История',description='Исторические исследования',division=self.division)
        self.client.force_login(self.student)
        self.mod_client = Client()
        self.mod_client.force_login(self.moderator)
        self.other_client = Client()
        self.other_client.force_login(self.other)
        self.curator_client = Client()
        self.curator_client.force_login(self.curator)

    def create_document(self):
        payload = {'title':'Исследование с текстом','abstract':'Аннотация исследования','kind':'RESEARCH','research_year':timezone.localdate().year,'section':self.section.pk,'keywords':'история','expected_revision':0,'document_body':json.dumps(text_document(),ensure_ascii=False),'document_comments':'[]','intent':'create_document'}
        response = self.client.post(reverse('research:new'), payload)
        self.assertEqual(response.status_code,302,response.content[:2000])
        work = Work.objects.get(owner=self.student)
        self.assertEqual(response.url,reverse('research:edit',args=[work.pk]))
        self.assertFalse(work.draft.main_file)
        return work

    def upload(self, work):
        response = self.client.post(reverse('research:upload_image',args=[work.pk]),{'image':SimpleUploadedFile('Вымышленный рисунок.PNG',image_bytes(metadata=True))})
        self.assertEqual(response.status_code,201,response.content[:1000])
        return response.json()

    def add_image_and_submit(self, work):
        image = self.upload(work)
        body = text_document()
        body['content'][0]['content'].append({'type':'image','attrs':image})
        payload = {'title':'Исследование с текстом','abstract':'Аннотация исследования','kind':'RESEARCH','research_year':timezone.localdate().year,'section':self.section.pk,'keywords':'история','expected_revision':work.draft_revision,'document_body':json.dumps(body,ensure_ascii=False),'document_comments':'[]'}
        self.assertEqual(self.client.post(reverse('research:edit',args=[work.pk]),payload).status_code,302)
        work.refresh_from_db()
        self.assertEqual(self.client.post(reverse('research:submit',args=[work.pk]),{'expected_revision':work.draft_revision,'confirm':'on'}).status_code,302)
        work.refresh_from_db()
        return image

    def test_optional_attachment_inline_images_have_scoped_and_public_permissions(self):
        work = self.create_document()
        image = self.add_image_and_submit(work)
        image_url = image['src']
        self.assertEqual(Client().get(image_url).status_code,404)
        self.assertEqual(self.other_client.get(image_url).status_code,404)
        response = self.mod_client.get(image_url)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response['X-Content-Type-Options'],'nosniff')
        b''.join(response.streaming_content)
        data = {'version_pk':work.current_version_id,'action':'APPROVED','confirm':'on'}
        self.assertEqual(self.mod_client.post(reverse('research:decision',args=[work.pk]),data).status_code,302)
        response = Client().get(image_url)
        self.assertEqual(response.status_code,200)
        b''.join(response.streaming_content)
        self.assertContains(Client().get(reverse('research:public_detail',args=[work.pk])),'Исследовательский текст')
        self.section.is_deleted = True
        self.section.save(update_fields=['is_deleted'])
        self.assertEqual(Client().get(image_url).status_code,404)

    def test_review_mixed_selection_resolve_restore_and_immutable_history(self):
        work = self.create_document()
        image = self.add_image_and_submit(work)
        source = copy.deepcopy(work.current_version.body)
        identity = str(uuid4())
        annotated = copy.deepcopy(source)
        annotated['content'][0]['content'][0]['marks'] = [{'type':'comment','attrs':{'id':identity}}]
        annotated['content'][0]['content'][1]['attrs']['commentIds'] = [identity]
        notes = [{'id':identity,'text':'Сопоставьте текст и изображение.','resolved':False}]
        review_data = {'version_pk':work.current_version_id,'action':'CHANGES_REQUESTED','comment':'Общий комментарий проверки.','confirm':'on','document_body':json.dumps(annotated,ensure_ascii=False),'document_comments':json.dumps(notes,ensure_ascii=False)}
        self.assertEqual(self.mod_client.post(reverse('research:decision',args=[work.pk]),review_data).status_code,302)
        work.refresh_from_db()
        decision = ModerationDecision.objects.get(version=work.current_version)
        self.assertEqual(decision.annotations,notes)
        self.assertEqual(work.draft.annotations,notes)
        corrected = copy.deepcopy(source)
        corrected['content'][0]['content'][0]['text'] = 'Исправленный текст'
        corrected_notes = [dict(notes[0],resolved=True)]
        payload = {'title':'Название осталось другим','abstract':'Новая аннотация','kind':'RESEARCH','research_year':2005,'section':self.section.pk,'keywords':'история','expected_revision':work.draft_revision,'document_body':json.dumps(corrected,ensure_ascii=False),'document_comments':json.dumps(corrected_notes,ensure_ascii=False)}
        self.assertEqual(self.client.post(reverse('research:edit',args=[work.pk]),payload).status_code,302)
        work.refresh_from_db()
        self.assertNotIn('commentIds',work.draft.body['content'][0]['content'][1]['attrs'])
        decision.refresh_from_db()
        self.assertEqual(decision.annotations,notes)
        with self.assertRaises(DatabaseError),transaction.atomic():
            ModerationDecision.objects.filter(pk=decision.pk).update(annotations=[])
        restore_url = reverse('research:restore_review',args=[work.pk,work.current_version_id])
        self.assertEqual(self.client.get(restore_url).status_code,200)
        revision = work.draft_revision
        self.assertEqual(self.client.post(restore_url,{'expected_revision':revision,'confirm':'on'}).status_code,302)
        work.refresh_from_db()
        self.assertEqual(work.draft.body,decision.annotated_body)
        self.assertEqual(work.draft.annotations,notes)
        self.assertEqual(work.draft.title,'Название осталось другим')
        self.assertEqual(work.draft.research_year,2005)
        self.assertEqual(self.client.post(restore_url,{'expected_revision':revision,'confirm':'on'}).status_code,200)
        self.assertEqual(self.other_client.post(restore_url,{'expected_revision':work.draft_revision,'confirm':'on'}).status_code,404)
        plain_payload = dict(payload, expected_revision=work.draft_revision, document_plain_mode='1', document_plain_text='Обычное исправление без JavaScript')
        self.assertEqual(self.client.post(reverse('research:edit',args=[work.pk]),plain_payload).status_code,302)
        work.refresh_from_db()
        self.assertTrue(work.draft.annotations[0]['resolved'])
        decision.refresh_from_db()
        self.assertFalse(decision.annotations[0]['resolved'])

    def test_cross_work_image_and_moderator_content_changes_rejected(self):
        work = self.create_document()
        image = self.upload(work)
        other_work = Work.objects.create(owner=self.other,division=self.division)
        WorkDraft.objects.create(work=other_work)
        foreign_body = {'type':'doc','content':[{'type':'paragraph','content':[{'type':'image','attrs':image}]}]}
        with self.assertRaises(ValidationError):
            clean_document(foreign_body,work=other_work)
        self.add_image_and_submit(work)
        body = text_document('Изменённый модератором текст')
        response = self.mod_client.post(reverse('research:decision',args=[work.pk]),{'version_pk':work.current_version_id,'action':'CHANGES_REQUESTED','comment':'Причина','confirm':'on','document_body':json.dumps(body),'document_comments':'[]'})
        self.assertEqual(response.status_code,200)
        self.assertFalse(ModerationDecision.objects.filter(version=work.current_version).exists())
        self.assertEqual(self.other_client.post(reverse('research:upload_image',args=[work.pk]),{'image':SimpleUploadedFile('x.png',image_bytes())}).status_code,404)

    def test_plain_text_fallback_and_cleanup_keep_referenced_images_and_logo(self):
        from django.core.management import call_command
        from pathlib import Path
        import os
        import time
        work = self.create_document()
        image = self.upload(work)
        stored = WorkImage.objects.get(pk=image['id'])
        old = time.time() - 48 * 3600
        os.utime(stored.image.path,(old,old))
        orphan = Path(self.media.name) / 'orphan.bin'
        orphan.write_bytes(b'orphan')
        os.utime(orphan,(old,old))
        call_command('cleanup_orphan_files',delete=True,minimum_age_hours=24,stdout=io.StringIO())
        self.assertTrue(stored.image.storage.exists(stored.image.name))
        self.assertFalse(orphan.exists())
        payload = {'title':'Текст без JavaScript','abstract':'Аннотация','kind':'RESEARCH','research_year':2005,'section':self.section.pk,'keywords':'история','expected_revision':work.draft_revision,'document_plain_mode':'1','document_plain_text':'Обычный текст\nВторая строка'}
        self.assertEqual(self.client.post(reverse('research:edit',args=[work.pk]),payload).status_code,302)
        work.refresh_from_db()
        self.assertEqual(work.draft.body['content'][0]['content'][0]['text'],'Обычный текст')

    def test_missing_inline_file_blocks_approval_and_upload_requires_csrf_and_post(self):
        work = self.create_document()
        image = self.add_image_and_submit(work)
        stored = WorkImage.objects.get(pk=image['id'])
        stored.image.storage.delete(stored.image.name)
        response = self.mod_client.post(reverse('research:decision',args=[work.pk]), {'version_pk':work.current_version_id,'action':'APPROVED','confirm':'on'})
        self.assertContains(response,'Изображение документа отсутствует')
        self.assertFalse(ModerationDecision.objects.filter(version=work.current_version).exists())
        self.assertEqual(self.client.get(image['src']).status_code,404)
        self.assertEqual(self.client.get(reverse('research:upload_image',args=[work.pk])).status_code,405)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.student)
        self.assertEqual(csrf.post(reverse('research:upload_image',args=[work.pk]), {'image':SimpleUploadedFile('x.png',image_bytes())}).status_code,403)
