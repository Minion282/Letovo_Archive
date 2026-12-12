import copy
from unittest.mock import patch

from django.core.exceptions import ValidationError, PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.http import Http404
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from . import test_document as support
from .deletion import delete_work
from .models import (Work, WorkDraft, WorkVersion, WorkImage, WorkAttachment,
                     WorkEvent, ModerationDecision, Notification, WorkLike, DeletedWorkIdentity)
from .services import save_draft, submit_work, decide_work, change_visibility, prepare_document
from .test_files import document_bytes


class PermanentDeletionTests(TestCase):
    setUp = support.DocumentWorkflowTests.setUp

    def work(self, status='DRAFT'):
        work = save_draft(self.student, None, dict(division=self.division, title='Удаляемая работа',
            abstract='Аннотация', keywords='история', kind='RESEARCH', section=self.section,
            research_year=2025, body=support.text_document('Исходное исследование'), annotations=[],
            main_file=SimpleUploadedFile('research.pdf', document_bytes('pdf'))))
        if status != 'DRAFT':
            submit_work(self.student, work.pk, work.draft_revision, True); work.refresh_from_db()
        if status in ('PUBLISHED', 'WITHDRAWN', 'REJECTED', 'CHANGES_REQUESTED'):
            action={'PUBLISHED':'APPROVED','WITHDRAWN':'APPROVED'}.get(status,status)
            decide_work(self.moderator, work.pk, work.current_version_id, action, comment='Результат проверки', confirm=True)
            work.refresh_from_db()
        if status == 'WITHDRAWN':
            change_visibility(self.curator, work.pk, 'PUBLISHED', 'withdraw', 'Снятие', True);work.refresh_from_db()
        return work

    def remove(self, actor, work):
        with self.captureOnCommitCallbacks(execute=True):
            delete_work(actor, work.pk, work.draft_revision, work.status, True)

    def test_owner_can_permanently_delete_unpublished_works_and_files(self):
        for status in [state for state in Work.Status.values if state != Work.Status.PUBLISHED]:
            with self.subTest(status=status):
                work=self.work(status);pk=work.pk;file=work.draft.main_file
                self.remove(self.student,work)
                self.assertFalse(Work.objects.filter(pk=pk).exists())
                for model in (WorkDraft,WorkVersion,WorkEvent,Notification,WorkLike,WorkAttachment,WorkImage):
                    self.assertFalse(model.objects.filter(work_id=pk).exists(),model)
                self.assertFalse(file.storage.exists(file.name))
                self.assertTrue(DeletedWorkIdentity.objects.filter(pk=pk).exists())
                self.assertEqual(self.other_client.get(reverse('research:public_detail',args=[pk])).status_code,404)

    def test_curator_deletes_another_owners_work_and_supplements_images_likes_decisions(self):
        work=self.work('CHANGES_REQUESTED')
        image=WorkImage.objects.create(work=work,original_name='picture.png',mime_type='image/png',width=100,height=100,
                                      image=SimpleUploadedFile('picture.png',support.image_bytes()))
        attachment=WorkAttachment.objects.create(work=work,original_name='source.pdf',mime_type='application/pdf',size=100,
                                                file=SimpleUploadedFile('source.pdf',document_bytes('pdf')))
        WorkLike.objects.create(work=work,user=self.curator)
        decision=ModerationDecision.objects.get(version__work=work)
        image_file=image.image;attachment_file=attachment.file
        self.remove(self.curator,work)
        self.assertFalse(ModerationDecision.objects.filter(pk=decision.pk).exists())
        self.assertFalse(image_file.storage.exists(image_file.name));self.assertFalse(attachment_file.storage.exists(attachment_file.name))
        self.assertTrue(Work.objects.filter(owner=self.student).count()==0)
        self.assertTrue(self.student.__class__.objects.filter(pk=self.student.pk).exists())

    def test_foreign_student_and_moderator_cannot_delete_or_see_delete_button(self):
        work=self.work('PENDING_REVIEW')
        for actor,client in ((self.other,self.other_client),(self.moderator,self.mod_client)):
            with self.subTest(role=actor.role):
                with self.assertRaises(Http404):self.remove(actor,work)
                self.assertEqual(client.get(reverse('research:delete',args=[work.pk])).status_code,404)
                self.assertEqual(client.post(reverse('research:delete',args=[work.pk]),{'confirm':'on','expected_status':work.status,'expected_revision':work.draft_revision}).status_code,404)
        self.assertTrue(Work.objects.filter(pk=work.pk).exists())

    def test_delete_requires_confirmation_current_revision_and_csrf(self):
        work=self.work();url=reverse('research:delete',args=[work.pk])
        self.assertEqual(self.client.get(url).status_code,200);self.assertTrue(Work.objects.filter(pk=work.pk).exists())
        self.assertEqual(self.client.post(url,{'expected_revision':work.draft_revision,'expected_status':work.status}).status_code,200)
        for revision,status in ((work.draft_revision-1,work.status),(work.draft_revision,'PUBLISHED')):
            with self.assertRaises(ValidationError):delete_work(self.student,work.pk,revision,status,True)
        secure=Client(enforce_csrf_checks=True);secure.force_login(self.student)
        self.assertEqual(secure.post(url,{'confirm':'on','expected_status':work.status,'expected_revision':work.draft_revision}).status_code,403)
        self.assertTrue(Work.objects.filter(pk=work.pk).exists())

    def test_guest_reader_inactive_and_forged_roles_cannot_delete(self):
        work=self.work();url=reverse('research:delete',args=[work.pk])
        self.assertEqual(Client().get(url).status_code,302)
        from accounts.models import User
        reader=User.objects.create_user('reader@deletion.test','ReaderPassword7!',full_name='Читатель',role='READER')
        reader_client=Client();reader_client.force_login(reader)
        self.assertEqual(reader_client.post(url,{'confirm':'on','expected_status':work.status,'expected_revision':work.draft_revision}).status_code,404)
        self.other.role='CURATOR'
        with self.assertRaises(Http404):self.remove(self.other,work)
        User.objects.filter(pk=self.student.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):self.remove(self.student,work)
        self.assertTrue(Work.objects.filter(pk=work.pk).exists())

    def test_rollback_restores_entire_work_and_keeps_files(self):
        work=self.work('PUBLISHED');file=work.draft.main_file;pk=work.pk
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    delete_work(self.curator,pk,work.draft_revision,work.status,True)
                    raise RuntimeError('Rollback')
        self.assertEqual(callbacks,[]);self.assertTrue(file.storage.exists(file.name))
        self.assertTrue(Work.objects.filter(pk=pk).exists());self.assertTrue(work.versions.exists())
        self.assertFalse(DeletedWorkIdentity.objects.filter(pk=pk).exists())

    def test_individual_versions_and_attachments_remain_immutable(self):
        work=self.work('PUBLISHED')
        attachment=WorkAttachment.objects.create(work=work,file=SimpleUploadedFile('source.pdf',document_bytes('pdf')),original_name='source.pdf',mime_type='application/pdf',size=100)
        for queryset in (WorkVersion.objects.filter(work=work),WorkAttachment.objects.filter(pk=attachment.pk)):
            with self.assertRaises(DatabaseError),transaction.atomic():queryset.delete()
            with self.assertRaises(DatabaseError),transaction.atomic():queryset.update(original_name='changed.pdf')
        with self.assertRaises(DatabaseError),transaction.atomic():ModerationDecision.objects.filter(version__work=work).delete()

    def test_retained_file_references_are_not_purged(self):
        work=self.work();other=self.work();shared=work.draft.main_file
        WorkDraft.objects.filter(work=other).update(main_file=shared.name)
        self.remove(self.student,work)
        self.assertTrue(shared.storage.exists(shared.name));self.assertTrue(Work.objects.filter(pk=other.pk).exists())

    def test_delayed_editor_prepare_cannot_recreate_deleted_work(self):
        work=self.work();pk=work.pk;self.remove(self.student,work)
        with self.assertRaises(Http404):prepare_document(self.student,str(pk),self.division)
        self.assertFalse(Work.objects.filter(pk=pk).exists())

    def test_published_and_private_urls_close_immediately(self):
        work=self.work('PUBLISHED');pk=work.pk;version=work.current_version_id
        response=self.curator_client.post(reverse('research:delete',args=[pk]),{'expected_revision':work.draft_revision,'expected_status':work.status,'confirm':'on'})
        self.assertEqual(response.status_code,302)
        for route,args in [('public_detail',[pk]),('public_download',[pk]),('detail',[pk]),('edit',[pk]),('delete',[pk]),('version_download',[pk,version])]:
            self.assertEqual(self.client.get(reverse('research:'+route,args=args)).status_code,404,route)
        self.assertEqual(self.client.post(reverse('research:submit',args=[pk]),{'confirm':'on','expected_revision':1}).status_code,404)


class ConcurrentDeletionTests(TransactionTestCase):
    setUp = support.DocumentWorkflowTests.setUp
    work = PermanentDeletionTests.work

    def test_two_deletes_commit_once_without_partial_history(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import close_old_connections
        work=self.work('WITHDRAWN');barrier=Barrier(2)
        def run(actor):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                try:
                    delete_work(actor,work.pk,work.draft_revision,work.status,True)
                    return 'deleted'
                except Http404:return 'missing'
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(run,[self.student,self.curator]))
        self.assertCountEqual(results,['deleted','missing'])
        self.assertFalse(Work.objects.filter(pk=work.pk).exists())
        self.assertEqual(DeletedWorkIdentity.objects.filter(pk=work.pk).count(),1)
