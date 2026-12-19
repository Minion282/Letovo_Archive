"""End-to-end service and HTTP boundaries between joined archive divisions."""
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Membership, User
from archive.models import ArchiveSettings, Bootstrap, Division, Section
from .access import private_works
from .models import Work
from .services import save_draft, submit_work, decide_work, recall_submission


BODY = {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Текст исследования без обязательного приложения.'}]}]}


class DivisionWorkBoundariesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Bootstrap.objects.get_or_create(pk=1)
        ArchiveSettings.objects.create(name='Исследования', organization='Вымышленная школа', description='Описание организации', about='Учебный архив')
        cls.curator = User.objects.create_user('curator@scopes.test', 'ScopesPassword-27!', role='CURATOR', full_name='Куратор')
        cls.mod_a = User.objects.create_user('a@scopes.test', 'ScopesPassword-27!', role='MODERATOR', full_name='Модератор А')
        cls.mod_b = User.objects.create_user('b@scopes.test', 'ScopesPassword-27!', role='MODERATOR', full_name='Модератор Б')
        cls.student = User.objects.create_user('student@scopes.test', 'ScopesPassword-27!', full_name='Ученик', school_class='10А', assigned_moderator=cls.mod_a)
        cls.a = Division.objects.create(name='Первый источник', description='Первый раздел материалов.')
        cls.b = Division.objects.create(name='Второй источник', description='Второй раздел материалов.', uses_topics=False)
        cls.category_a = Section.objects.create(division=cls.a, name='История', description='Исторические исследования.')
        cls.category_b = Section.objects.create(division=cls.b, name='История', description='Другой источник исторических работ.')
        for division in (cls.a, cls.b):
            for moderator in (cls.mod_a, cls.mod_b):
                Membership.objects.create(user=moderator, division=division, moderator_status='APPROVED')
        Membership.objects.create(user=cls.student, division=cls.a, assigned_moderator=cls.mod_a)
        Membership.objects.create(user=cls.student, division=cls.b, assigned_moderator=cls.mod_b)

    def draft(self, division, category):
        return save_draft(self.student, None, {
            'division': division, 'section': category, 'title': division.name,
            'research_year': timezone.localdate().year, 'abstract': 'Описание метода и выводов.',
            'keywords': 'история', 'body': BODY,
        })

    def pending(self, division, category):
        work = self.draft(division, category)
        return submit_work(self.student, work.pk, work.draft_revision, True)

    def test_text_only_work_is_assigned_and_published_in_its_division(self):
        work = self.pending(self.b, self.category_b)
        self.assertFalse(work.current_version.main_file)
        self.assertFalse(private_works(self.mod_a).filter(pk=work.pk).exists())
        self.assertTrue(private_works(self.mod_b).filter(pk=work.pk).exists())
        decide_work(self.mod_b, work.pk, work.current_version_id, 'APPROVED', confirm=True)
        self.assertEqual(self.client.get(reverse('research:public_detail', args=[work.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('research:public_download', args=[work.pk])).status_code, 404)

    def test_forged_category_from_other_division_is_atomic(self):
        with self.assertRaises(ValidationError):
            self.draft(self.a, self.category_b)
        self.assertFalse(Work.objects.exists())

    def test_owner_cannot_move_existing_work_to_other_division(self):
        work = self.draft(self.a, self.category_a)
        with self.assertRaises(ValidationError):
            save_draft(self.student, work.pk, {'section': self.category_b}, work.draft_revision)
        work.refresh_from_db()
        self.assertEqual(work.division_id, self.a.pk)
        self.assertEqual(work.draft.section_id, self.category_a.pk)

    def test_legacy_global_assignment_does_not_grant_moderation_in_second_division(self):
        work = self.pending(self.b, self.category_b)
        with self.assertRaises(Http404):
            decide_work(self.mod_a, work.pk, work.current_version_id, 'APPROVED', confirm=True)
        self.client.force_login(self.mod_a)
        self.assertEqual(self.client.get(reverse('research:detail', args=[work.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('research:decision', args=[work.pk])).status_code, 404)

    def test_assignment_in_first_division_does_not_replace_missing_second_assignment(self):
        Membership.objects.filter(user=self.student, division=self.b).update(assigned_moderator=None)
        first = self.pending(self.a, self.category_a)
        second = self.draft(self.b, self.category_b)
        submit_work(self.student, second.pk, second.draft_revision, True)
        second.refresh_from_db()
        self.assertEqual(second.status, 'PENDING_REVIEW')
        self.assertEqual(first.status, 'PENDING_REVIEW')
        for moderator in (self.mod_a, self.mod_b):
            self.client.force_login(moderator)
            self.assertEqual(self.client.get(reverse('research:decision', args=[second.pk])).status_code, 404)

    def test_membership_required_to_create_in_a_division(self):
        Membership.objects.filter(user=self.student, division=self.b).delete()
        with self.assertRaises(ValidationError):
            self.draft(self.b, self.category_b)
        self.assertFalse(Work.objects.exists())

    def test_student_dashboard_uses_selected_division_and_cannot_override_it_in_query(self):
        first = self.draft(self.a, self.category_a)
        self.draft(self.b, self.category_b)
        self.client.force_login(self.student)
        self.assertRedirects(self.client.get(reverse('research:index')), reverse('accounts:choose_division'), fetch_redirect_response=False)
        session = self.client.session
        session['active_division_id'] = self.a.pk
        session.save()
        response = self.client.get(reverse('research:index'), {'division': self.b.pk})
        self.assertEqual([work.pk for work in response.context['page_obj']], [first.pk])
        self.assertEqual(response.context['assigned_moderator'], self.mod_a)

    def test_curator_filter_and_work_rows_display_division(self):
        first = self.draft(self.a, self.category_a)
        self.draft(self.b, self.category_b)
        self.client.force_login(self.curator)
        response = self.client.get(reverse('research:index'), {'division': self.a.pk})
        self.assertEqual([work.pk for work in response.context['page_obj']], [first.pk])
        self.assertContains(response, 'name="division"')
        self.assertContains(response, self.a.name)

    def test_new_work_requires_main_text_even_when_an_attachment_exists(self):
        from tempfile import TemporaryDirectory
        from .test_files import document_bytes
        with TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            work = save_draft(self.student, None, {
                'division': self.a, 'section': self.category_a, 'title': 'Только приложение',
                'research_year': timezone.localdate().year, 'abstract': 'Описание.', 'keywords': 'история',
                'main_file': SimpleUploadedFile('research.pdf', document_bytes('pdf')),
            })
            with self.assertRaisesMessage(ValidationError, 'основной текст'):
                submit_work(self.student, work.pk, work.draft_revision, True)
            # Imported V1.1 works retain the documented file-only workflow.
            Work.objects.filter(pk=work.pk).update(legacy_file_only=True)
            submitted = submit_work(self.student, work.pk, work.draft_revision, True)
            self.assertEqual(submitted.status, 'PENDING_REVIEW')

    def test_deleted_division_blocks_stale_recall_and_decision_but_preserves_history(self):
        work = self.pending(self.a, self.category_a)
        Division.objects.filter(pk=self.a.pk).update(is_deleted=True, is_active=False)
        with self.assertRaises(Http404):
            recall_submission(self.student, work.pk, work.current_version_id, True)
        with self.assertRaises(Http404):
            decide_work(self.mod_a, work.pk, work.current_version_id, 'APPROVED', confirm=True)
        self.assertTrue(private_works(self.curator).filter(pk=work.pk).exists())
        self.assertTrue(private_works(self.student).filter(pk=work.pk).exists())
        self.assertEqual(work.versions.count(), 1)
