"""HTTP coverage for dependent choices, public author consent and research year."""
from config.test_helpers import division_fixture, DOCUMENT_BODY
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from archive.models import ArchiveSettings, Section, Topic
from .forms import DraftForm
from .models import Work, WorkDraft, WorkVersion
from .test_files import document_bytes


class ResearchEditorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.curator = user_model.objects.create_user('editor-curator@example.test', 'ResearchEditor27!', full_name='Тестовый куратор', role='CURATOR')
        cls.moderator = user_model.objects.create_user('editor-moderator@example.test', 'ResearchEditor27!', full_name='Тестовый модератор', role='MODERATOR', moderator_status='APPROVED')
        cls.student = user_model.objects.create_user('editor-student@example.test', 'ResearchEditor27!', full_name='Имя из профиля', role='STUDENT', school_class='10А', assigned_moderator=cls.moderator)
        ArchiveSettings.objects.create(name='Учебный архив', description='Тест', organization='Школа', about='Тест', registration_code_hash='unused')
        cls.division = division_fixture()
        cls.section = Section.objects.create(description='Описание категории для тестов.', name='История')
        cls.other_section = Section.objects.create(description='Описание категории для тестов.', name='Обществознание')
        cls.archived_section = Section.objects.create(description='Описание категории для тестов.', name='Архивный раздел', is_active=False)
        cls.topic = Topic.objects.create(description='Описание темы для тестов.', section=cls.section, name='Источники')
        cls.other_topic = Topic.objects.create(description='Описание темы для тестов.', section=cls.other_section, name='Городская среда')
        cls.archived_topic = Topic.objects.create(description='Описание темы для тестов.', section=cls.section, name='Архивная тема', is_active=False)
        cls.hidden_topic = Topic.objects.create(description='Описание темы для тестов.', section=cls.archived_section, name='Тема архивного раздела')

    def setUp(self):
        self.media = TemporaryDirectory()
        self.media_override = override_settings(MEDIA_ROOT=Path(self.media.name))
        self.media_override.enable()
        self.addCleanup(self.media.cleanup)
        self.addCleanup(self.media_override.disable)
        self.client.force_login(self.student)

    def upload(self):
        return SimpleUploadedFile('editor.pdf', document_bytes('pdf'), content_type='application/octet-stream')

    def payload(self, **changes):
        data = {'document_body': DOCUMENT_BODY, 'title': 'Исследование о городе', 'abstract': 'Описание вымышленного исследования.', 'kind': 'RESEARCH', 'section': self.section.pk, 'topic': self.topic.pk, 'keywords': 'история, город', 'public_author': '', 'expected_revision': 0, 'main_file': self.upload()}
        data.update(changes)
        return data

    def create_work(self, **changes):
        response = self.client.post(reverse('research:new'), self.payload(**changes))
        self.assertEqual(response.status_code, 302, response.content[:2000])
        return Work.objects.latest('created_at')

    def test_new_form_starts_without_other_sections_topics_and_defaults_year(self):
        response = self.client.get(reverse('research:new'))
        self.assertEqual(response.status_code, 200)
        form = response.context['form']
        self.assertEqual(list(form.fields['topic'].queryset), [])
        self.assertEqual(form['research_year'].value(), timezone.localdate().year)
        self.assertNotContains(response, self.other_topic.name)
        self.assertNotContains(response, self.archived_topic.name)
        self.assertNotContains(response, self.hidden_topic.name)

    def test_topics_endpoint_only_returns_active_topics_of_active_chosen_section(self):
        response = self.client.get(reverse('research:topics'), {'section': self.section.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'section': self.section.pk, 'topics': [{'id': self.topic.pk, 'name': self.topic.name}]})
        self.assertIn('no-store', response['Cache-Control'])
        for value in ('', 'wrong', -1, self.archived_section.pk):
            response = self.client.get(reverse('research:topics'), {'section': value})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {'section': None, 'topics': []})

    def test_topics_endpoint_checks_role_login_and_http_method(self):
        self.assertEqual(Client().get(reverse('research:topics'), {'section': self.section.pk}).status_code, 302)
        self.assertEqual(self.client.post(reverse('research:topics'), {'section': self.section.pk}).status_code, 405)
        self.client.force_login(self.moderator)
        self.assertEqual(self.client.get(reverse('research:topics'), {'section': self.section.pk}).status_code, 403)

    def test_edit_hides_objects_from_other_roles(self):
        work = self.create_work()
        self.client.force_login(self.moderator)
        self.assertEqual(self.client.get(reverse('research:edit', args=[work.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('research:edit', args=[work.pk]), {'title': 'Подмена'}).status_code, 404)

    def test_edit_only_shows_current_sections_topics(self):
        work = self.create_work()
        response = self.client.get(reverse('research:edit', args=[work.pk]))
        self.assertEqual(list(response.context['form'].fields['topic'].queryset), [self.topic])
        self.assertNotContains(response, self.other_topic.name)
        self.assertNotContains(response, self.archived_topic.name)

    def test_forged_topic_cannot_change_saved_metadata_or_file(self):
        work = self.create_work()
        original = WorkDraft.objects.get(work=work)
        response = self.client.post(reverse('research:edit', args=[work.pk]), self.payload(title='Подмена', topic=self.other_topic.pk, expected_revision=work.draft_revision))
        self.assertEqual(response.status_code, 200)
        self.assertIn('topic', response.context['form'].errors)
        saved = WorkDraft.objects.get(work=work)
        self.assertEqual(saved.title, original.title)
        self.assertEqual(saved.main_file.name, original.main_file.name)
        self.assertEqual(saved.topic_id, self.topic.pk)

    def test_no_js_refresh_keeps_metadata_and_existing_file_without_saving_upload(self):
        work = self.create_work()
        original = WorkDraft.objects.get(work=work)
        files_before = sorted(path.relative_to(self.media.name) for path in Path(self.media.name).rglob('*') if path.is_file())
        response = self.client.post(reverse('research:edit', args=[work.pk]), self.payload(title='Несохранённые изменения', abstract='Текст остаётся в форме', section=self.other_section.pk, topic=self.topic.pk, research_year=2023, public_author='Псевдоним', public_author_consent='on', expected_revision=work.draft_revision, intent='refresh_topics'))
        self.assertEqual(response.status_code, 200)
        form = response.context['form']
        self.assertEqual(form['title'].value(), 'Несохранённые изменения')
        self.assertEqual(form['abstract'].value(), 'Текст остаётся в форме')
        self.assertEqual(form['public_author'].value(), 'Псевдоним')
        self.assertEqual(str(form['research_year'].value()), '2023')
        self.assertEqual(str(form['section'].value()), str(self.other_section.pk))
        self.assertEqual(form['topic'].value(), '')
        self.assertEqual(list(form.fields['topic'].queryset), [self.other_topic])
        self.assertContains(response, 'Выбранный новый файл нужно выбрать повторно')
        self.assertContains(response, original.original_name)
        saved = WorkDraft.objects.get(work=work)
        self.assertEqual(saved.title, original.title)
        self.assertEqual(saved.main_file.name, original.main_file.name)
        work.refresh_from_db()
        self.assertEqual(work.draft_revision, 1)
        self.assertEqual(sorted(path.relative_to(self.media.name) for path in Path(self.media.name).rglob('*') if path.is_file()), files_before)

    def test_no_js_refresh_of_new_form_creates_no_work_or_file(self):
        response = self.client.post(reverse('research:new'), self.payload(intent='refresh_topics'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Work.objects.count(), 0)
        self.assertFalse(any(path.is_file() for path in Path(self.media.name).rglob('*')))

    def test_account_checkbox_uses_fresh_profile_name_and_ignores_forged_name(self):
        get_user_model().objects.filter(pk=self.student.pk).update(full_name='Актуальное имя из базы')
        work = self.create_work(use_account_name='on', public_author='<script>' + 'x' * 500 + '</script>')
        self.assertEqual(work.draft.public_author, 'Актуальное имя из базы')
        response = self.client.post(reverse('research:submit', args=[work.pk]), {'expected_revision': work.draft_revision, 'confirm': 'on'})
        self.assertEqual(response.status_code, 302, response.content[:2000])
        snapshot = WorkVersion.objects.get(work=work)
        get_user_model().objects.filter(pk=self.student.pk).update(full_name='Новое имя после отправки')
        snapshot.refresh_from_db()
        self.assertEqual(snapshot.public_author, 'Актуальное имя из базы')

    def test_manual_name_requires_explicit_consent_and_blank_name_is_allowed(self):
        response = self.client.post(reverse('research:new'), self.payload(public_author='Публичный псевдоним'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('public_author_consent', response.context['form'].errors)
        self.assertFalse(Work.objects.exists())
        work = self.create_work(public_author='Публичный псевдоним', public_author_consent='on')
        self.assertEqual(work.draft.public_author, 'Публичный псевдоним')

    def test_form_user_is_optional_for_existing_callers_but_required_for_account_checkbox(self):
        form = DraftForm(self.payload())
        self.assertTrue(form.is_valid(), form.errors)
        form = DraftForm(self.payload(use_account_name='on'))
        self.assertFalse(form.is_valid())
        self.assertIn('use_account_name', form.errors)

    def test_year_rejects_future_and_too_old_values(self):
        for year in (1899, timezone.localdate().year + 1):
            response = self.client.post(reverse('research:new'), self.payload(research_year=year))
            self.assertEqual(response.status_code, 200)
            self.assertIn('research_year', response.context['form'].errors)
        self.assertFalse(Work.objects.exists())
        self.assertEqual(self.create_work(research_year=1900).draft.research_year, 1900)

    def test_year_legacy_omission_defaults_new_preserves_existing_and_blank_is_incomplete(self):
        work = self.create_work()
        self.assertEqual(work.draft.research_year, timezone.localdate().year)
        response = self.client.post(reverse('research:edit', args=[work.pk]), self.payload(research_year=2020, expected_revision=work.draft_revision))
        self.assertEqual(response.status_code, 302)
        work.refresh_from_db()
        response = self.client.post(reverse('research:edit', args=[work.pk]), self.payload(expected_revision=work.draft_revision))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(WorkDraft.objects.get(work=work).research_year, 2020)
        work.refresh_from_db()
        response = self.client.post(reverse('research:edit', args=[work.pk]), self.payload(research_year='', expected_revision=work.draft_revision))
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(WorkDraft.objects.get(work=work).research_year)
        work.refresh_from_db()
        response = self.client.post(reverse('research:submit', args=[work.pk]), {'expected_revision': work.draft_revision, 'confirm': 'on'})
        self.assertEqual(response.status_code, 200)
        work.refresh_from_db()
        self.assertEqual(work.status, 'DRAFT')
