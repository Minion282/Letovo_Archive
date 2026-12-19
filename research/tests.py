from config.test_helpers import division_fixture, DOCUMENT_BODY
import tempfile
from pathlib import Path
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from archive.models import ArchiveSettings, Section, Topic
from .models import Work, WorkDraft, WorkVersion, WorkEvent, ModerationDecision, Notification
from .test_files import document_bytes
from .validators import MIME_TYPES


class ResearchHttpTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.curator = User.objects.create_user('curator@example.test','ResearchDemo7!42',full_name='Вымышленный Куратор',role='CURATOR')
        cls.moderator = User.objects.create_user('moderator@example.test','ResearchDemo7!42',full_name='Вымышленный Модератор',role='MODERATOR',moderator_status='APPROVED')
        cls.other_mod = User.objects.create_user('othermoderator@example.test','ResearchDemo7!42',full_name='Другой Модератор',role='MODERATOR',moderator_status='APPROVED')
        cls.student = User.objects.create_user('student@example.test','ResearchDemo7!42',full_name='Вымышленный Ученик',role='STUDENT',school_class='10А',assigned_moderator=cls.moderator)
        cls.stranger = User.objects.create_user('stranger@example.test','ResearchDemo7!42',full_name='Другой Ученик',role='STUDENT',school_class='Year 12')
        ArchiveSettings.objects.create(name='Тестовый архив',description='Вымышленные материалы',organization='Тестовая школа',about='Локальный архив',registration_code_hash='unused')
        cls.division = division_fixture()
        cls.division.uses_topics = False
        cls.division.save(update_fields=['uses_topics'])
        cls.section = Section.objects.create(description='Описание категории для тестов.', name='История')
        cls.topic = Topic.objects.create(description='Описание темы для тестов.', section=cls.section,name='История города')
        cls.second_section = Section.objects.create(description='Описание категории для тестов.', name='Общество')

    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.media_settings = override_settings(MEDIA_ROOT=Path(self.media.name))
        self.media_settings.enable()
        self.addCleanup(self.media.cleanup)
        self.addCleanup(self.media_settings.disable)
        self.client.force_login(self.student)

    def upload(self, extension='pdf', content=None):
        return SimpleUploadedFile('Вымышленная работа.' + extension.upper(),content if content is not None else document_bytes(extension),content_type='application/octet-stream')

    def create_draft(self, extension='pdf', **overrides):
        payload = {'document_body': DOCUMENT_BODY, 'title':'История города и Memory','abstract':'Исследование вымышленных источников.','kind':'RESEARCH','section':self.section.pk,'topic':self.topic.pk,'keywords':'История, история, City','public_author':'','expected_revision':0,'main_file':self.upload(extension)}
        payload.update(overrides)
        response = self.client.post(reverse('research:new'),payload)
        self.assertEqual(response.status_code,302, response.content[:2000])
        return Work.objects.order_by('-created_at').first()

    def send(self,work):
        work.refresh_from_db()
        response = self.client.post(reverse('research:submit',args=[work.pk]),{'expected_revision':work.draft_revision,'confirm':'on'})
        self.assertEqual(response.status_code,302,response.content[:2000])
        work.refresh_from_db()
        return work.current_version

    def decide(self,work,action,comment='',version=None):
        self.client.force_login(self.moderator)
        work.refresh_from_db()
        return self.client.post(reverse('research:decision',args=[work.pk]),{'version_pk':version or work.current_version_id,'action':action,'comment':comment,'confirm':'on'})

    def test_full_http_two_return_cycles_immutable_snapshots_and_publication(self):
        work = self.create_draft('pptx')
        self.assertEqual(work.draft.keywords,'История, City')
        first = self.send(work)
        self.assertEqual(work.status,'PENDING_REVIEW')
        self.assertEqual(self.decide(work,'CHANGES_REQUESTED','Добавьте источники.').status_code,302)
        self.assertEqual(Notification.objects.filter(user=self.student).count(),1)
        for extension in ('docx','pdf'):
            self.client.force_login(self.student)
            work.refresh_from_db()
            old_snapshot = work.current_version
            response = self.client.post(reverse('research:edit',args=[work.pk]),{'title':'Доработанное исследование','abstract':'Новая аннотация','kind':'RESEARCH','section':self.section.pk,'topic':self.topic.pk,'keywords':'История, City','public_author':'','expected_revision':work.draft_revision,'main_file':self.upload(extension)})
            self.assertEqual(response.status_code,302,response.content[:2000])
            self.assertTrue(old_snapshot.main_file.storage.exists(old_snapshot.main_file.name))
            self.send(work)
            action = 'CHANGES_REQUESTED' if extension == 'docx' else 'APPROVED'
            self.assertEqual(self.decide(work,action,'Проверьте вывод.' if action == 'CHANGES_REQUESTED' else '').status_code,302)
        work.refresh_from_db()
        self.assertEqual(work.status,'PUBLISHED')
        self.assertEqual(work.versions.count(),3)
        self.assertEqual(ModerationDecision.objects.count(),3)
        self.assertEqual(Notification.objects.filter(user=self.student).count(),3)
        guest = Client()
        response = guest.get(reverse('research:public_detail',args=[work.pk]))
        self.assertEqual(response.status_code,200)
        self.assertNotContains(response,self.student.email)
        self.assertNotContains(response,'Проверьте вывод.')
        self.assertNotContains(response,self.student.full_name)
        response = guest.get(reverse('research:public_download',args=[work.pk]))
        self.assertEqual(response['Content-Type'],'application/pdf')
        self.assertEqual(response['X-Content-Type-Options'],'nosniff')
        self.assertIn('attachment',response['Content-Disposition'])
        self.assertIn('no-store',response['Cache-Control'])
        self.assertEqual(b''.join(response.streaming_content),document_bytes('pdf'))
        self.assertEqual(guest.get(reverse('research:version_download',args=[work.pk,first.pk])).status_code,302)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse('research:notifications')).status_code,200)
        notification = Notification.objects.filter(user=self.student).first()
        self.assertEqual(self.client.post(reverse('research:notification_read',args=[notification.pk])).status_code,302)
        notification.refresh_from_db()
        self.assertIsNotNone(notification.read_at)

    def test_submission_without_assignment_preserves_file_and_waits_for_moderator(self):
        self.client.force_login(self.stranger)
        work = self.create_draft('docx')
        original = work.draft.main_file.name
        response = self.client.post(reverse('research:submit',args=[work.pk]),{'expected_revision':work.draft_revision,'confirm':'on'})
        self.assertEqual(response.status_code, 302)
        work.refresh_from_db()
        self.assertEqual(work.status, 'PENDING_REVIEW')
        self.assertEqual(work.versions.count(), 1)
        self.assertEqual(work.current_version.main_file.name, original)
        self.assertEqual(work.draft.main_file.name,original)
        self.assertTrue(work.draft.main_file.storage.exists(original))

    def test_invalid_replacement_and_wrong_classification_keep_accepted_file(self):
        work = self.create_draft('pdf')
        original = work.draft.main_file.name
        payload = {'title':'Новые данные','abstract':'Аннотация','kind':'PROJECT','section':self.section.pk,'topic':self.topic.pk,'keywords':'','public_author':'','expected_revision':work.draft_revision,'main_file':self.upload('pdf',b'%PDF-1.4\ninvalid')}
        response = self.client.post(reverse('research:edit',args=[work.pk]),payload)
        self.assertEqual(response.status_code,200)
        self.assertEqual(WorkDraft.objects.get(work=work).main_file.name,original)
        payload.pop('main_file')
        self.second_section.is_active = False
        self.second_section.save(update_fields=['is_active'])
        payload['section'] = self.second_section.pk
        response = self.client.post(reverse('research:edit',args=[work.pk]),payload)
        self.assertIn('section', response.context['form'].errors)
        self.assertEqual(WorkVersion.objects.count(),0)

    def test_access_roles_private_drafts_old_versions_and_forged_decision(self):
        work = self.create_draft('pptx')
        self.client.force_login(self.moderator)
        self.assertEqual(self.client.get(reverse('research:detail',args=[work.pk])).status_code,404)
        self.client.force_login(self.student)
        version = self.send(work)
        self.assertEqual(self.client.post(reverse('research:decision',args=[work.pk]),{'version_pk':version.pk,'action':'APPROVED','confirm':'on'}).status_code,404)
        for user in (self.other_mod,self.stranger):
            self.client.force_login(user)
            for name,args in [('detail',[work.pk]),('version_download',[work.pk,version.pk]),('draft_download',[work.pk])]:
                self.assertEqual(self.client.get(reverse('research:'+name,args=args)).status_code,404)
        self.client.force_login(self.moderator)
        self.assertEqual(self.client.get(reverse('research:detail',args=[work.pk])).status_code,200)
        self.assertEqual(self.client.get(reverse('research:draft_download',args=[work.pk])).status_code,404)
        self.assertEqual(self.client.get(reverse('research:edit',args=[work.pk])).status_code,404)
        self.assertEqual(self.client.get(reverse('research:version_download',args=[work.pk,version.pk])).status_code,200)

    def test_duplicate_stale_decision_and_rejection_terminal(self):
        work = self.create_draft()
        version = self.send(work)
        response = self.decide(work,'REJECTED','  ')
        self.assertEqual(response.status_code,200)
        self.assertFalse(ModerationDecision.objects.exists())
        self.assertEqual(self.decide(work,'REJECTED','Работа не соответствует теме.').status_code,302)
        self.assertEqual(self.decide(work,'APPROVED',version=version.pk).status_code,200)
        self.assertEqual(ModerationDecision.objects.count(),1)
        self.assertEqual(Notification.objects.count(),1)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse('research:edit',args=[work.pk])).status_code,404)
        self.assertEqual(self.client.post(reverse('research:submit',args=[work.pk]),{'expected_revision':2,'confirm':'on'}).status_code,404)
        self.assertEqual(Client().get(reverse('research:public_detail',args=[work.pk])).status_code,404)

    def test_curator_direct_pptx_publication_withdraw_restore_same_snapshot(self):
        self.client.force_login(self.curator)
        work = self.create_draft('pptx',public_author='Вымышленный исследователь',public_author_consent='on')
        version = self.send(work)
        self.assertEqual(work.status,'PUBLISHED')
        self.assertFalse(ModerationDecision.objects.filter(version=version).exists())
        guest = Client()
        download = guest.get(reverse('research:public_download',args=[work.pk]))
        self.assertEqual(download['Content-Type'],MIME_TYPES['.pptx'])
        b''.join(download.streaming_content)
        response = self.client.post(reverse('research:visibility',args=[work.pk]),{'expected_status':'PUBLISHED','action':'withdraw','reason':'Проверка разрешения.','confirm':'on'})
        self.assertEqual(response.status_code,302)
        self.assertEqual(guest.get(reverse('research:public_detail',args=[work.pk])).status_code,404)
        self.assertEqual(guest.get(reverse('research:public_download',args=[work.pk])).status_code,404)
        self.assertNotContains(guest.get(reverse('archive:catalog')),'История города и Memory')
        response = self.client.post(reverse('research:visibility',args=[work.pk]),{'expected_status':'WITHDRAWN','action':'restore','reason':'','confirm':'on'})
        self.assertEqual(response.status_code,302)
        work.refresh_from_db()
        self.assertEqual(work.published_version_id,version.pk)
        self.assertEqual(guest.get(reverse('research:public_detail',args=[work.pk])).status_code,200)

    def test_missing_file_and_snapshot_database_immutability(self):
        self.client.force_login(self.curator)
        work = self.create_draft()
        version = self.send(work)
        with self.assertRaises(DatabaseError),transaction.atomic():
            WorkVersion.objects.filter(pk=version.pk).update(title='Подмена')
        version.main_file.storage.delete(version.main_file.name)
        self.assertEqual(Client().get(reverse('research:public_download',args=[work.pk])).status_code,404)
        self.assertEqual(self.client.post(reverse('research:visibility',args=[work.pk]),{'expected_status':'PUBLISHED','action':'withdraw','reason':'Файл утрачен','confirm':'on'}).status_code,302)
        response = self.client.post(reverse('research:visibility',args=[work.pk]),{'expected_status':'WITHDRAWN','action':'restore','confirm':'on'})
        self.assertContains(response,'Исходный файл отсутствует')
        work.refresh_from_db()
        self.assertEqual(work.status,'WITHDRAWN')

    def test_csrf_safe_methods_xss_and_inactive_session(self):
        work = self.create_draft(title='<script>alert(1)</script>')
        response = self.client.get(reverse('research:detail',args=[work.pk]))
        self.assertContains(response,'&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertNotContains(response,'<script>alert(1)</script>')
        self.assertEqual(self.client.get(reverse('research:notification_read',args=[123])).status_code,405)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.student)
        self.assertEqual(csrf.post(reverse('research:submit',args=[work.pk]),{'expected_revision':work.draft_revision,'confirm':'on'}).status_code,403)
        get_user_model().objects.filter(pk=self.student.pk).update(is_active=False)
        self.assertEqual(self.client.get(reverse('research:detail',args=[work.pk])).status_code,302)

    def test_failed_storage_write_and_transaction_rollback_leave_no_reference(self):
        work = self.create_draft()
        original = work.draft.main_file.name
        with patch('django.core.files.storage.filesystem.FileSystemStorage._save',side_effect=OSError('write failure')):
            response = self.client.post(reverse('research:edit',args=[work.pk]),{'title':'New','abstract':'Text','kind':'RESEARCH','section':self.section.pk,'keywords':'','expected_revision':work.draft_revision,'main_file':self.upload('pptx')})
        self.assertContains(response,'Не удалось сохранить файл')
        self.assertEqual(WorkDraft.objects.get(work=work).main_file.name,original)
        self.assertTrue(WorkDraft.objects.get(work=work).main_file.storage.exists(original))

    def test_foreign_notification_and_version_ids_are_hidden(self):
        work = self.create_draft()
        self.send(work)
        self.decide(work,'CHANGES_REQUESTED','Исправьте аннотацию.')
        notification = Notification.objects.get(user=self.student)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(reverse('research:notification_read',args=[notification.pk])).status_code,404)
        self.assertNotContains(self.client.get(reverse('research:notifications')),'Исправьте аннотацию.')
        self.assertEqual(Notification.objects.get(pk=notification.pk).read_at,None)

    def test_database_rollback_removes_new_upload_preserving_old_reference(self):
        from .services import save_draft
        work = self.create_draft()
        original = work.draft.main_file.name
        before = {path.relative_to(self.media.name).as_posix() for path in Path(self.media.name).rglob('*') if path.is_file()}
        with patch.object(WorkDraft, 'save', side_effect=IntegrityError('simulated rollback')):
            with self.assertRaises(IntegrityError):
                save_draft(self.student, work.pk, {'title':'New title','main_file':self.upload('docx')},work.draft_revision)
        after = {path.relative_to(self.media.name).as_posix() for path in Path(self.media.name).rglob('*') if path.is_file()}
        self.assertEqual(before,after)
        self.assertEqual(WorkDraft.objects.get(work=work).main_file.name,original)

    def test_returned_draft_updates_visible_to_owner_and_curator_only(self):
        work = self.create_draft('pptx')
        original_title = work.draft.title
        original_abstract = work.draft.abstract
        self.send(work)
        self.assertEqual(self.decide(work, 'CHANGES_REQUESTED', 'Уточните вывод.').status_code, 302)
        self.client.force_login(self.student)
        work.refresh_from_db()
        edited_title = 'Неотправленное название доработки'
        edited_abstract = 'Закрытая новая аннотация текущего черновика.'
        response = self.client.post(reverse('research:edit', args=[work.pk]), {
            'title': edited_title, 'abstract': edited_abstract, 'kind': 'RESEARCH',
            'section': self.section.pk, 'topic': self.topic.pk, 'keywords': 'история',
            'public_author': '', 'expected_revision': work.draft_revision,
            'main_file': self.upload('docx'),
        })
        self.assertEqual(response.status_code, 302)
        draft_url = reverse('research:draft_download', args=[work.pk])
        for viewer in (self.student, self.curator):
            self.client.force_login(viewer)
            response = self.client.get(reverse('research:detail', args=[work.pk]))
            self.assertContains(response, f'<h1>{edited_title}</h1>', html=True)
            self.assertContains(response, edited_abstract)
            self.assertContains(response, draft_url)
            self.assertEqual(self.client.get(draft_url).status_code, 200)
        self.client.force_login(self.moderator)
        response = self.client.get(reverse('research:detail', args=[work.pk]))
        self.assertContains(response, f'<h1>{original_title}</h1>', html=True)
        self.assertContains(response, original_abstract)
        self.assertNotContains(response, edited_title)
        self.assertNotContains(response, edited_abstract)
        self.assertNotContains(response, draft_url)
        self.assertEqual(self.client.get(draft_url).status_code, 404)
        self.assertNotContains(self.client.get(reverse('research:index') + '?status=all'), edited_title)
