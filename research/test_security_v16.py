"""Abuse boundaries for the V1.6 authentication, document and asset changes."""
import copy
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import RequestDataTooBig, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.http import Http404, HttpResponse
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import path, reverse

from guard.models import AuthBucket
from guard.uploads import BoundedAggregateUploadHandler
from .document import clean_document, render_document
from .review_fields import clean_metadata_comments, correction_metadata_comments
from . import test_document as support
from .models import WorkVersion, ModerationDecision
from archive.models import ArchiveSettings
from .services import decide_work, save_draft, submit_work


def upload_probe(request):
    return HttpResponse(str(len(request.FILES)))


urlpatterns = [path('test-upload/',upload_probe)]


@override_settings(AUTH_THROTTLE_ENABLED=True, AUTH_THROTTLE_IP_LIMIT=3,
                   AUTH_THROTTLE_IDENTITY_LIMIT=2, AUTH_THROTTLE_WINDOW=600)
class AuthenticationThrottleSecurityTests(TestCase):
    def test_login_budget_is_shared_across_client_sessions_and_untrusted_proxy_headers(self):
        url = reverse('accounts:login')
        with patch('guard.middleware.time.time',return_value=1201):
            for index in range(2):
                client = Client()
                response = client.post(url, {'username':'missing@example.test','password':'wrong'},
                                       REMOTE_ADDR='192.0.2.1', HTTP_X_FORWARDED_FOR=f'198.51.100.{index}')
                self.assertEqual(response.status_code,200)
            response = Client().post(url, {'username':'missing@example.test','password':'wrong'},
                                     REMOTE_ADDR='192.0.2.1', HTTP_X_FORWARDED_FOR='203.0.113.200')
        self.assertEqual(response.status_code,429)
        self.assertIn('no-store',response['Cache-Control'])
        self.assertEqual(response['Retry-After'],'599')
        self.assertTrue(all(len(key)==64 and 'missing' not in key for key in AuthBucket.objects.values_list('key',flat=True)))

    def test_identity_cycling_cannot_escape_ip_budget_and_window_recovers(self):
        url=reverse('accounts:login')
        with patch('guard.middleware.time.time',return_value=1201):
            for index in range(3):
                self.assertEqual(Client().post(url,{'username':f'user{index}@example.test','password':'wrong'},REMOTE_ADDR='192.0.2.2').status_code,200)
            self.assertEqual(Client().post(url,{'username':'fourth@example.test','password':'wrong'},REMOTE_ADDR='192.0.2.2').status_code,429)
        with patch('guard.middleware.time.time',return_value=1801):
            self.assertEqual(Client().post(url,{'username':'fourth@example.test','password':'wrong'},REMOTE_ADDR='192.0.2.2').status_code,200)

    @override_settings(AUTH_THROTTLE_IP_LIMIT=2)
    def test_registration_plan_code_verification_uses_same_shared_ip_budget(self):
        url=reverse('accounts:registration_plan')
        with patch('guard.middleware.time.time',return_value=1201):
            for _ in range(2):
                self.assertNotEqual(Client().post(url,{'registration_code':'invalid'},REMOTE_ADDR='192.0.2.3').status_code,429)
            self.assertEqual(Client().post(url,{'registration_code':'invalid'},REMOTE_ADDR='192.0.2.3').status_code,429)

    @override_settings(AUTH_THROTTLE_IP_LIMIT=1)
    def test_reads_and_different_real_clients_are_not_locked_out(self):
        url=reverse('accounts:login')
        with patch('guard.middleware.time.time',return_value=1201):
            self.assertEqual(Client().post(url,{'username':'same@example.test','password':'wrong'},REMOTE_ADDR='192.0.2.4').status_code,200)
            self.assertEqual(Client().get(url,REMOTE_ADDR='192.0.2.4').status_code,200)
            self.assertEqual(Client().post(url,{'username':'same@example.test','password':'wrong'},REMOTE_ADDR='192.0.2.5').status_code,200)


class AggregateUploadSecurityTests(SimpleTestCase):
    @override_settings(MAX_UPLOAD_BYTES=8)
    def test_aggregate_counter_cannot_be_reset_by_next_file(self):
        handler=BoundedAggregateUploadHandler(RequestFactory().post('/'))
        handler.maximum_bytes=8
        self.assertEqual(handler.receive_data_chunk(b'12345',0),b'12345')
        self.assertIsNone(handler.file_complete(5))
        with self.assertRaises(RequestDataTooBig):handler.receive_data_chunk(b'6789',0)

    def test_dishonest_or_missing_length_does_not_bypass_stream_limit(self):
        for declared in (None,1):
            handler=BoundedAggregateUploadHandler();handler.maximum_bytes=8
            handler.handle_raw_input(None,{},declared,b'boundary')
            handler.receive_data_chunk(b'12345678',0)
            with self.assertRaises(RequestDataTooBig):handler.receive_data_chunk(b'9',8)

    def test_large_declared_length_rejected_before_file_decode(self):
        handler=BoundedAggregateUploadHandler();handler.maximum_bytes=8
        with self.assertRaises(RequestDataTooBig):handler.handle_raw_input(None,{},9,b'boundary')


@override_settings(ROOT_URLCONF=__name__, DEBUG=False, MAX_UPLOAD_BYTES=4)
class MultipartRequestSecurityTests(SimpleTestCase):
    def test_actual_multipart_aggregate_is_rejected_before_view_receives_files(self):
        response=Client().post('/test-upload/',{
            'one':SimpleUploadedFile('first.bin',b'a' * (700 * 1024)),
            'two':SimpleUploadedFile('second.bin',b'b' * (700 * 1024)),
        })
        self.assertEqual(response.status_code,400)
        self.assertNotIn(b'Traceback',response.content)

    def test_unexpected_extra_file_fields_cannot_bypass_global_file_count(self):
        response=Client().post('/test-upload/',{f'file{index}':SimpleUploadedFile('small.bin',b'a') for index in range(5)})
        self.assertEqual(response.status_code,400)
        self.assertNotIn(b'Traceback',response.content)


class ClosedMarkdownSchemaSecurityTests(SimpleTestCase):
    def test_new_markdown_nodes_render_text_as_text_and_reject_dom_attributes(self):
        payload='<img src=x onerror=alert(1)><script>bad()</script>'
        for body in [
            {'type':'doc','content':[{'type':'codeBlock','attrs':{'language':'html'},'content':[{'type':'text','text':payload}]}]},
            {'type':'doc','content':[{'type':'table','content':[{'type':'tableRow','content':[{'type':'tableCell','content':[{'type':'paragraph','content':[{'type':'text','text':payload}]}]}]}]}]},
        ]:
            html=str(render_document(body))
            self.assertNotIn('<script>',html);self.assertNotIn('<img src=x',html)
            self.assertIn('&lt;script&gt;',html)
        for bad in [
            {'type':'doc','content':[{'type':'table','attrs':{'onclick':'bad()'},'content':[]}]},
            support.text_document('text',[{'type':'code','attrs':{'__proto__':{'onclick':'bad()'}}}]),
            {'type':'doc','content':[{'type':'codeBlock','attrs':{'language':'x" onclick="bad'},'content':[]}]},
            {'type':'doc','content':[{'type':'table','content':[{'type':'tableRow','content':[{'type':'tableCell','attrs':{'colspan':1000000},'content':[]}]}]}]},
        ]:
            with self.subTest(body=bad),self.assertRaises(ValidationError):clean_document(bad)

    def test_metadata_comment_schema_rejects_forged_anchors_and_non_scalar_fields(self):
        comment={'id':str(uuid4()),'field':'title','text':'Исправьте','resolved':False}
        for field in [[],{},None,'cover_image','attachment:not-a-uuid']:
            with self.subTest(field=field),self.assertRaises(ValidationError):clean_metadata_comments([dict(comment,field=field)])
        for mutation in [dict(comment,id=str(uuid4())),dict(comment,text='Подменённое замечание'),dict(comment,field='abstract')]:
            with self.subTest(mutation=mutation),self.assertRaises(ValidationError):correction_metadata_comments([comment],[mutation])


class WorkflowPrivilegeSecurityTests(TestCase):
    setUp=support.DocumentWorkflowTests.setUp
    create_document=support.DocumentWorkflowTests.create_document

    def pending(self):
        work=self.create_document()
        submit_work(self.student,work.pk,work.draft_revision,True);work.refresh_from_db();return work

    def test_forged_actor_role_cannot_edit_or_moderate(self):
        work=self.pending()
        self.student.role='CURATOR'
        before=work.versions.count()
        with self.assertRaises(Http404):
            save_draft(self.student,work.pk,{'title':'Подмена'},work.draft_revision,commit_curator=True)
        self.student.role='MODERATOR'
        with self.assertRaises(Http404):
            decide_work(self.student,work.pk,work.current_version_id,'APPROVED',confirm=True)
        work.refresh_from_db();self.assertEqual(work.status,'PENDING_REVIEW');self.assertEqual(work.versions.count(),before)

    def test_foreign_supplement_review_anchor_and_incomplete_csrf_cannot_write_decision(self):
        work=self.pending();before=work.versions.count()
        note={'id':str(uuid4()),'field':'attachment:'+str(uuid4()),'text':'Чужой материал','resolved':False}
        with self.assertRaises(ValidationError):decide_work(self.moderator,work.pk,work.current_version_id,'CHANGES_REQUESTED',comment='Исправьте',confirm=True,metadata_comments=[note])
        csrf=Client(enforce_csrf_checks=True);csrf.force_login(self.moderator)
        self.assertEqual(csrf.post(reverse('research:decision',args=[work.pk]),{'version_pk':work.current_version_id,'action':'APPROVED','confirm':'on'}).status_code,403)
        work.refresh_from_db();self.assertEqual(work.status,'PENDING_REVIEW');self.assertEqual(work.versions.count(),before)
        self.assertFalse(work.current_version.__class__.objects.get(pk=work.current_version_id).work.events.filter(action='APPROVED').exists())


    def test_disabled_card_photos_cannot_be_bypassed_with_existing_inline_image(self):
        work=self.create_document()
        image=support.DocumentWorkflowTests.upload(self,work)
        ArchiveSettings.objects.filter(pk=1).update(allow_card_images=False)
        revision=work.draft_revision
        with self.assertRaises(ValidationError):
            save_draft(self.student,work.pk,{'cover_image':image['id']},revision)
        work.refresh_from_db();self.assertEqual(work.draft_revision,revision)
        self.assertIsNone(work.draft.cover_image_id)
        submit_work(self.student,work.pk,work.draft_revision,True);work.refresh_from_db()
        count=work.versions.count()
        with self.assertRaises(ValidationError):
            decide_work(self.moderator,work.pk,work.current_version_id,'APPROVED',confirm=True,review_data={'cover_image':image['id']})
        work.refresh_from_db();self.assertEqual(work.status,'PENDING_REVIEW');self.assertEqual(work.versions.count(),count)

    def test_field_comment_ids_text_and_unresolved_guard_cannot_be_forged(self):
        work=self.pending();note={'id':str(uuid4()),'field':'title','text':'Уточните название','resolved':False}
        decide_work(self.moderator,work.pk,work.current_version_id,'CHANGES_REQUESTED',comment='Исправьте поле',confirm=True,metadata_comments=[note])
        work.refresh_from_db();count=work.versions.count();revision=work.draft_revision
        for forged in [[],[dict(note,text='Удалите ограничение')],[dict(note,field='abstract')]]:
            with self.subTest(comments=forged),self.assertRaises(ValidationError):
                save_draft(self.student,work.pk,{'metadata_comments':forged},revision)
        with self.assertRaises(ValidationError):submit_work(self.student,work.pk,revision,True)
        work.refresh_from_db();self.assertEqual(work.draft_revision,revision);self.assertEqual(work.versions.count(),count)
        save_draft(self.student,work.pk,{'metadata_comments':[dict(note,resolved=True)]},revision)
        work.refresh_from_db();submit_work(self.student,work.pk,work.draft_revision,True)
        work.refresh_from_db();self.assertEqual(work.status,'PENDING_REVIEW');self.assertEqual(work.versions.count(),count+1)
        self.assertEqual(ModerationDecision.objects.get(version__work=work).metadata_comments,[note])


@override_settings(ROOT_URLCONF=__name__, DEBUG=False, MAX_UPLOAD_BYTES=16)
class MultipartRequestSecurityTests(TestCase):
    def test_http_aggregate_file_bytes_rejected_before_view_accepts_unexpected_fields(self):
        response = Client().post('/test-upload/', {
            'first': SimpleUploadedFile('one.bin', b'a' * 600000),
            'unexpected': SimpleUploadedFile('two.bin', b'b' * 600000),
        })
        self.assertEqual(response.status_code, 400)
        self.assertNotContains(response, 'Traceback', status_code=400)
        self.assertNotContains(response, 'site-packages', status_code=400)

    def test_http_file_count_limit_applies_even_to_unused_fields(self):
        response = Client().post('/test-upload/', {
            f'extra-{index}': SimpleUploadedFile(f'{index}.bin', b'x')
            for index in range(5)
        })
        self.assertEqual(response.status_code, 400)
        self.assertNotContains(response, 'Traceback', status_code=400)
