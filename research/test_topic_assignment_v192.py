from datetime import date
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import Membership
from archive.models import Section, Topic
from . import test_document as fixtures
from .models import ModerationDecision, Work, WorkDraft
from .services import save_draft, submit_work
from .test_files import document_bytes


class DeferredClassificationTests(TestCase):
    setUp = fixtures.DocumentWorkflowTests.setUp

    def draft(self, author=None, category=None, **fields):
        author = author or self.student
        category = category or self.section
        return save_draft(author, None, {
            'division': self.division, 'section': category, 'title': 'Название исследования',
            'abstract': 'Аннотация для проверки', 'keywords': 'история',
            'body': fixtures.text_document(), **fields,
        })

    def enable_topics(self):
        self.division.uses_topics = True
        self.division.save(update_fields=['uses_topics'])

    def test_submit_with_no_moderator_or_topic_then_assign_and_publish(self):
        self.enable_topics()
        membership = Membership.objects.get(user=self.student, division=self.division)
        membership.assigned_moderator = None
        membership.save(update_fields=['assigned_moderator'])
        work = self.draft()
        work = submit_work(self.student, work.pk, work.draft_revision, True)
        self.assertEqual(work.status, Work.Status.PENDING_REVIEW)
        page = reverse('research:decision', args=[work.pk])
        self.assertEqual(self.mod_client.get(page).status_code, 404)
        self.client.post(reverse('accounts:moderator_request', args=[self.division.pk]), {
            'title': work.current_version.title, 'abstract': work.current_version.abstract,
        })
        assign = reverse('accounts:assignment', args=[self.student.pk])
        self.curator_client.post(assign, {'division_id': self.division.pk, 'work': work.pk, 'moderator': self.moderator.pk})
        self.assertEqual(self.mod_client.get(page).status_code, 200)
        data = {'version_pk': work.current_version_id, 'action': 'APPROVED', 'confirm': 'on', 'review_title': 'Название после проверки'}
        response = self.mod_client.post(page, data)
        self.assertContains(response, 'В данной категории отсутствуют подходящие темы.')
        self.assertContains(response, 'Отменить публикацию')
        work.refresh_from_db()
        self.assertEqual(work.versions.count(), 1)
        self.assertEqual(work.status, Work.Status.PENDING_REVIEW)
        self.assertFalse(ModerationDecision.objects.filter(version__work=work).exists())

        topic = Topic.objects.create(section=self.section, name='Новая тема', description='Создана после отправки')
        response = self.mod_client.post(page, data)
        self.assertContains(response, topic.name)
        self.assertEqual(self.mod_client.post(page, {**data, 'assign_topic': '1', 'review_topic': topic.pk}).status_code, 302)
        work.refresh_from_db()
        self.assertEqual(work.status, Work.Status.PUBLISHED)
        self.assertEqual(work.published_version.topic_id, topic.pk)
        self.assertEqual(work.published_version.title, 'Название после проверки')

    def test_student_cannot_choose_topic_but_preserves_already_assigned_topic(self):
        self.enable_topics()
        valid = Topic.objects.create(section=self.section, name='Назначенная тема', description='Описание')
        other = Topic.objects.create(section=self.section, name='Другая тема', description='Описание')
        work = self.draft(topic=other)
        self.assertIsNone(work.draft.topic_id)
        WorkDraft.objects.filter(work=work).update(topic=valid)
        work = save_draft(self.student, work.pk, {'topic': other}, work.draft_revision)
        self.assertEqual(work.draft.topic_id, valid.pk)
        work = submit_work(self.student, work.pk, work.draft_revision, True)
        response = self.mod_client.post(reverse('research:decision', args=[work.pk]), {
            'action': 'APPROVED', 'version_pk': work.current_version_id, 'confirm': 'on',
        })
        self.assertEqual(response.status_code, 302)
        work.refresh_from_db()
        self.assertEqual(work.published_version.topic_id, valid.pk)

    def test_moderator_can_approve_without_publishing_then_finish_with_a_topic(self):
        self.enable_topics()
        work = self.draft()
        work = submit_work(self.student, work.pk, work.draft_revision, True)
        review = reverse('research:decision', args=[work.pk])
        finish = reverse('research:finish_publication', args=[work.pk])
        public = reverse('research:public_detail', args=[work.pk])
        payload = {'action': 'APPROVED', 'version_pk': work.current_version_id, 'confirm': 'on'}
        self.assertContains(self.mod_client.post(review, payload), 'Одобрить и отложить публикацию')
        self.assertEqual(self.mod_client.post(review, {
            **payload, 'assign_topic': '1', 'topic_action': 'defer', 'review_title': 'Название после одобрения',
        }).status_code, 302)
        work.refresh_from_db()
        self.assertEqual(work.status, Work.Status.AWAITING_TOPIC)
        self.assertEqual(work.current_version.title, 'Название после одобрения')
        self.assertEqual(work.current_version.decision.action, ModerationDecision.Action.APPROVED_PENDING_TOPIC)
        self.assertIsNone(work.published_version_id)
        self.assertEqual(Client().get(public).status_code, 404)
        self.assertEqual(self.client.get(finish).status_code, 404)
        self.assertContains(self.mod_client.get(finish), 'Публикация работы невозможна до назначения темы.')
        self.assertContains(self.mod_client.get(reverse('research:moderator_students')), 'Одобрено · ожидает тему')

        other = Section.objects.create(division=self.division, name='Другая категория', description='Описание')
        wrong = Topic.objects.create(section=other, name='Другая тема', description='Описание')
        data = {'version_pk': work.current_version_id}
        self.assertEqual(self.mod_client.post(finish, {**data, 'topic': wrong.pk}).status_code, 200)
        work.refresh_from_db()
        self.assertEqual(work.status, Work.Status.AWAITING_TOPIC)
        topic = Topic.objects.create(section=self.section, name='Подходящая тема', description='Описание')
        self.assertEqual(self.mod_client.post(finish, {**data, 'topic': topic.pk}).status_code, 302)
        work.refresh_from_db()
        self.assertEqual(work.status, Work.Status.PUBLISHED)
        self.assertEqual(work.published_version.topic_id, topic.pk)
        self.assertEqual(ModerationDecision.objects.filter(version__work=work).count(), 1)
        self.assertEqual(Client().get(public).status_code, 200)

    def test_assignment_uses_category_and_title_and_rejects_closed_work(self):
        work = self.draft()
        closed = Section.objects.create(division=self.division, name='Закрытая категория', description='Описание')
        blocked = self.draft(category=closed, title='Старый черновик')
        closed.is_active = False
        closed.save(update_fields=['is_active'])
        form = self.curator_client.get(reverse('accounts:user_detail', args=[self.student.pk]))
        self.assertContains(form, f'{self.section.name} — {work.title}')
        self.assertNotContains(form, blocked.title)
        other = self.draft(author=self.other)
        membership = Membership.objects.get(user=self.student, division=self.division)
        membership.assigned_moderator = None
        membership.save(update_fields=['assigned_moderator'])
        self.client.post(reverse('accounts:moderator_request', args=[self.division.pk]), {
            'title': work.draft.title, 'abstract': work.draft.abstract,
        })
        for invalid in [blocked, other]:
            self.curator_client.post(reverse('accounts:assignment', args=[self.student.pk]), {
                'division_id': self.division.pk, 'work': invalid.pk, 'moderator': self.moderator.pk,
            })
        membership.refresh_from_db()
        self.assertIsNone(membership.assigned_moderator_id)

    def test_hidden_and_closed_rules_and_work_title_export(self):
        self.section.is_hidden = True
        self.section.save(update_fields=['is_hidden'])
        pending = self.draft(title='Открытый для доработки черновик')
        self.section.is_active = False
        self.section.save(update_fields=['is_active'])
        with self.assertRaises(ValidationError):
            submit_work(self.student, pending.pk, pending.draft_revision, True)
        with self.assertRaises(ValidationError):
            self.draft()
        work = self.draft(author=self.curator, main_file=SimpleUploadedFile('source.pdf', document_bytes('pdf')))
        work = submit_work(self.curator, work.pk, work.draft_revision, True)
        public = reverse('research:public_detail', args=[work.pk])
        download = reverse('research:public_download', args=[work.pk])
        division_url = reverse('archive:division_detail', args=[self.division.pk])
        export = reverse('archive:section_work_titles', args=[self.section.pk])
        guest = Client()
        self.assertNotContains(guest.get(division_url), self.section.name)
        self.assertEqual(guest.get(public).status_code, 404)
        self.assertEqual(guest.get(download).status_code, 404)
        self.assertEqual(self.curator_client.get(reverse('research:detail', args=[work.pk])).status_code, 200)
        self.assertEqual(self.client.get(export).status_code, 403)
        lines = self.curator_client.get(export).content.decode('utf-8-sig').splitlines()
        self.assertCountEqual(lines, [work.title, pending.title])
        self.section.is_hidden = False
        self.section.save(update_fields=['is_hidden'])
        self.assertEqual(guest.get(public).status_code, 200)
        self.assertEqual(guest.get(download).status_code, 200)

    def test_year_follows_archive_calendar_but_preserves_historical_year(self):
        with patch('research.forms.timezone.localdate', return_value=date(2030, 1, 1)):
            page = self.client.get(reverse('research:new'))
            field = page.context['form']['research_year']
            self.assertEqual(field.value(), 2030)
            self.assertEqual(field.field.widget.attrs['max'], 2030)
        work = self.draft(research_year=2022)
        with patch('research.forms.timezone.localdate', return_value=date(2031, 1, 1)):
            page = self.client.get(reverse('research:edit', args=[work.pk]))
            self.assertEqual(page.context['form']['research_year'].value(), 2022)
