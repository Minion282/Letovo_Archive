"""Asset publication, ownership and upload policy boundaries."""
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.test import Client, TestCase
from django.urls import reverse
from archive.models import ArchiveSettings
from . import test_document as support
from .assets import clean_attachment_ids, clean_cover
from .assets_models import WorkAttachment
from .models import Work, WorkDraft, WorkImage
from .services import save_draft, submit_work, decide_work
from .test_files import document_bytes


class AssetSecurityTests(TestCase):
    setUp = support.DocumentWorkflowTests.setUp

    def draft(self, actor=None):
        return save_draft(actor or self.student,None,{'division':self.division,'title':'Материалы исследования','abstract':'Описание файлов','kind':'RESEARCH','research_year':2003,'section':self.section,'keywords':'история','body':support.text_document(),'annotations':[]})

    def attachment(self, work, client=None, suffix='pdf'):
        data = document_bytes('pdf') if suffix=='pdf' else support.image_bytes(metadata=True)
        response=(client or self.client).post(reverse('research:upload_attachment',args=[work.pk]),{'file':SimpleUploadedFile('Дополнение.'+suffix,data)})
        self.assertEqual(response.status_code,201,response.content[:1000]);return response.json()

    def cover(self, work, client=None):
        response=(client or self.client).post(reverse('research:upload_cover',args=[work.pk]),{'image':SimpleUploadedFile('Карточка.png',support.image_bytes(size=(1200,675),metadata=True))})
        self.assertEqual(response.status_code,201,response.content[:1000]);return response.json()

    def attach_and_submit(self, work, ids=None, cover=None):
        work=save_draft(self.student,work.pk,{'attachments':ids or [],'cover_image':cover},work.draft_revision)
        submit_work(self.student,work.pk,work.draft_revision,True);work.refresh_from_db();return work

    def test_uploaded_orphans_private_references_closed_and_file_is_immutable(self):
        work=self.draft();asset=self.attachment(work);other=self.draft(self.other)
        self.assertEqual(Client().get(asset['url']).status_code,404)
        self.assertEqual(self.other_client.get(asset['url']).status_code,404)
        self.assertEqual(self.mod_client.get(asset['url']).status_code,404)
        response=self.client.get(asset['url']);self.assertEqual(response.status_code,200)
        self.assertEqual(response['X-Content-Type-Options'],'nosniff');self.assertIn('attachment',response['Content-Disposition']);b''.join(response.streaming_content)
        for refs in [[asset['id'],asset['id']],[str(uuid4())],['not-a-uuid'],asset['id']]:
            with self.assertRaises(ValidationError):clean_attachment_ids(refs,work)
        with self.assertRaises(ValidationError):clean_attachment_ids([asset['id']],other)
        with self.assertRaises(DatabaseError),transaction.atomic():WorkAttachment.objects.filter(pk=asset['id']).update(original_name='Подмена')
        with self.assertRaises(DatabaseError),transaction.atomic():WorkAttachment.objects.filter(pk=asset['id']).delete()

    def test_only_published_selected_files_and_cover_are_public(self):
        work=self.draft();selected=self.attachment(work);orphan=self.attachment(work,suffix='png');photo=self.cover(work)
        work=self.attach_and_submit(work,[selected['id']],photo['id'])
        self.assertEqual(self.mod_client.get(selected['url']).status_code,200)
        self.assertEqual(self.mod_client.get(orphan['url']).status_code,404)
        decide_work(self.moderator,work.pk,work.current_version_id,'APPROVED',confirm=True);work.refresh_from_db()
        guest=Client()
        self.assertEqual(guest.get(selected['url']).status_code,200)
        self.assertEqual(guest.get(orphan['url']).status_code,404)
        self.assertEqual(guest.get(photo['src']).status_code,200)
        self.assertEqual(guest.get(reverse('research:document_image',args=[work.pk,photo['id']])).status_code,404)
        ArchiveSettings.objects.filter(pk=1).update(allow_card_images=False)
        self.assertEqual(guest.get(photo['src']).status_code,404)
        self.assertEqual(self.client.get(photo['src']).status_code,200)
        ArchiveSettings.objects.filter(pk=1).update(allow_card_images=True)
        self.assertEqual(guest.get(photo['src']).status_code,200)

    def test_moderator_staged_cover_is_bound_to_own_authenticated_session(self):
        work=self.attach_and_submit(self.draft())
        photo=self.cover(work,self.mod_client)
        self.assertEqual(self.mod_client.get(photo['src']).status_code,200)
        another_session=Client();another_session.force_login(self.moderator)
        self.assertEqual(another_session.get(photo['src']).status_code,404)
        self.assertEqual(Client().get(photo['src']).status_code,404)
        decide_work(self.moderator,work.pk,work.current_version_id,'APPROVED',confirm=True,review_data={'cover_image':photo['id']})
        self.assertEqual(Client().get(photo['src']).status_code,200)

    def test_hidden_photo_policy_blocks_new_student_and_moderator_uploads(self):
        work=self.draft();pending=self.attach_and_submit(self.draft())
        ArchiveSettings.objects.filter(pk=1).update(allow_card_images=False)
        before=WorkImage.objects.count()
        for client,target in [(self.client,work),(self.mod_client,pending)]:
            response=client.post(reverse('research:upload_cover',args=[target.pk]),{'image':SimpleUploadedFile('Фото.png',support.image_bytes())})
            self.assertEqual(response.status_code,403)
        self.assertEqual(WorkImage.objects.count(),before)
        self.cover(pending,self.curator_client)

    def test_cross_work_cover_reference_and_untrusted_uploads_rejected(self):
        work=self.draft();other=self.draft(self.other);photo=self.cover(work)
        with self.assertRaises(ValidationError):clean_cover(photo['id'],other)
        before=WorkAttachment.objects.count()
        for name,data in [('payload.html',b'<script>bad</script>'),('picture.svg',b'<svg onload="bad"/>'),('fake.pdf',b'not a pdf')]:
            response=self.client.post(reverse('research:upload_attachment',args=[work.pk]),{'file':SimpleUploadedFile(name,data)})
            self.assertEqual(response.status_code,400)
        self.assertEqual(WorkAttachment.objects.count(),before)
        self.assertEqual(self.other_client.post(reverse('research:upload_attachment',args=[work.pk]),{'file':SimpleUploadedFile('Документ.pdf',document_bytes('pdf'))}).status_code,404)
        csrf=Client(enforce_csrf_checks=True);csrf.force_login(self.student)
        self.assertEqual(csrf.post(reverse('research:upload_cover',args=[work.pk]),{'image':SimpleUploadedFile('Фото.png',support.image_bytes())}).status_code,403)

    def test_moderator_cannot_publish_an_unsubmitted_owner_photo(self):
        work=self.draft()
        orphan=self.cover(work)
        work=self.attach_and_submit(work)
        self.assertEqual(self.mod_client.get(orphan['src']).status_code,404)
        before=work.versions.count()
        with self.assertRaises(ValidationError):
            decide_work(self.moderator,work.pk,work.current_version_id,'APPROVED',confirm=True,review_data={'cover_image':orphan['id']})
        work.refresh_from_db()
        self.assertEqual(work.status,Work.Status.PENDING_REVIEW)
        self.assertEqual(work.versions.count(),before)
        self.assertIsNone(work.current_version.cover_image_id)

    def test_removing_a_supplement_never_rewrites_the_previous_version(self):
        work=self.draft();first=self.attachment(work);second=self.attachment(work)
        work=self.attach_and_submit(work,[first['id'],second['id']])
        original=work.current_version
        decide_work(self.moderator,work.pk,original.pk,'CHANGES_REQUESTED',comment='Уточните дополнительные материалы.',confirm=True)
        work.refresh_from_db()
        work=save_draft(self.student,work.pk,{'attachments':[second['id']]},work.draft_revision)
        submit_work(self.student,work.pk,work.draft_revision,True);work.refresh_from_db()
        decide_work(self.moderator,work.pk,work.current_version_id,'APPROVED',confirm=True)
        original.refresh_from_db()
        self.assertEqual(original.attachments,[first['id'],second['id']])
        self.assertEqual(Client().get(first['url']).status_code,404)
        self.assertEqual(Client().get(second['url']).status_code,200)
        self.assertEqual(self.client.get(first['url']).status_code,200)

    def test_curator_can_replace_a_published_card_photo_without_losing_history(self):
        work=self.draft();first=self.cover(work)
        work=self.attach_and_submit(work,cover=first['id'])
        decide_work(self.moderator,work.pk,work.current_version_id,'APPROVED',confirm=True);work.refresh_from_db()
        original=work.published_version
        second=self.cover(work,self.curator_client)
        work=save_draft(self.curator,work.pk,{'cover_image':second['id']},work.draft_revision,commit_curator=True)
        work.refresh_from_db();original.refresh_from_db()
        self.assertEqual(original.cover_image_id,WorkImage.objects.get(pk=first['id']).pk)
        self.assertEqual(str(work.published_version.cover_image_id),second['id'])
        self.assertNotEqual(work.published_version_id,original.pk)
        self.assertEqual(Client().get(first['src']).status_code,404)
        self.assertEqual(Client().get(second['src']).status_code,200)
        self.assertEqual(self.curator_client.get(first['src']).status_code,200)


    def test_hidden_policy_cannot_be_bypassed_with_stored_photo_reference(self):
        work=self.draft();first=self.cover(work);second=self.cover(work)
        work=save_draft(self.student,work.pk,{'cover_image':first['id']},work.draft_revision)
        ArchiveSettings.objects.filter(pk=1).update(allow_card_images=False)
        before=work.draft_revision
        with self.assertRaises(ValidationError):
            save_draft(self.student,work.pk,{'cover_image':second['id']},work.draft_revision)
        work.refresh_from_db()
        self.assertEqual(work.draft_revision,before)
        self.assertEqual(str(work.draft.cover_image_id),first['id'])
        work=save_draft(self.student,work.pk,{'cover_image':first['id']},work.draft_revision)
        submit_work(self.student,work.pk,work.draft_revision,True);work.refresh_from_db()
        with self.assertRaises(ValidationError):
            decide_work(self.moderator,work.pk,work.current_version_id,'APPROVED',confirm=True,review_data={'cover_image':second['id']})
        decide_work(self.moderator,work.pk,work.current_version_id,'APPROVED',confirm=True,review_data={'cover_image':first['id']})
        self.assertEqual(Client().get(first['src']).status_code,404)
