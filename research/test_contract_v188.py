"""Regression contracts found by the full audit against the original and latest requirements."""
import copy, json
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, SimpleTestCase
from django.urls import reverse
from research import test_document as support
from research.test_files import document_bytes
from research.models import ModerationDecision
from research.services import save_draft, submit_work, decide_work
from research.document import validate_review

class FullContractRegressionTests(TestCase):
    setUp = support.DocumentWorkflowTests.setUp

    def pending(self, kind='RESEARCH'):
        data = dict(division=self.division, title='Проверка требования', abstract='Аннотация для проверки', keywords='архив', kind=kind, research_year=2026, section=self.section, topic=None, public_author='', annotations=[])
        if kind == 'MATERIAL':
            data.update(body={}, main_file=SimpleUploadedFile('material.pdf', document_bytes('pdf')))
        else:
            data['body'] = support.text_document('Текст исследования')
        work = save_draft(self.student, None, data)
        submit_work(self.student, work.pk, work.draft_revision, True)
        work.refresh_from_db()
        return work

    def test_C001_empty_divisions_message_includes_curator_contact(self):
        self.division.is_active = False
        self.division.save(update_fields=['is_active'])
        for user in (self.student, self.moderator):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                response = self.client.get(reverse('accounts:choose_division'))
                self.assertContains(response, 'обратитесь к куратору')
                self.assertTrue(self.curator.email in response.content.decode(), 'C001: curator email absent')
                self.assertTrue(self.curator.full_name in response.content.decode(), 'C001: curator name absent')

    def test_C002_moderator_can_return_research_as_material_for_author_file_upload(self):
        work = self.pending()
        decide_work(self.moderator, work.pk, work.current_version_id, 'CHANGES_REQUESTED', comment='Нужен файл материала вместо исследования.', confirm=True, review_data={'kind': 'MATERIAL'})
        work.refresh_from_db()
        self.assertEqual(work.status, 'CHANGES_REQUESTED')
        self.assertEqual(work.draft.kind, 'MATERIAL')
        self.assertFalse(work.draft.main_file)
        with self.assertRaises(ValidationError):
            submit_work(self.student, work.pk, work.draft_revision, True)
        work = save_draft(self.student, work.pk, {'main_file': SimpleUploadedFile('material.pdf', document_bytes('pdf'))}, work.draft_revision)
        submit_work(self.student, work.pk, work.draft_revision, True)
        work.refresh_from_db()
        decide_work(self.moderator, work.pk, work.current_version_id, 'APPROVED', confirm=True)
        work.refresh_from_db()
        self.assertEqual(work.status, 'PUBLISHED')
        self.assertEqual(work.published_version.kind, 'MATERIAL')

    def test_converting_research_to_material_does_not_bypass_publication_file_guard(self):
        work = self.pending()
        source = work.current_version_id
        with self.assertRaises(ValidationError):
            decide_work(self.moderator, work.pk, source, 'APPROVED', confirm=True, review_data={'kind': 'MATERIAL'})
        work.refresh_from_db()
        self.assertEqual(work.status, 'PENDING_REVIEW')
        self.assertEqual(work.current_version_id, source)
        self.assertEqual(work.versions.count(), 1)

    def test_C003_material_cannot_be_published_as_new_research_without_text(self):
        work = self.pending('MATERIAL')
        version = work.current_version_id
        with self.assertRaises(ValidationError):
            decide_work(self.moderator, work.pk, version, 'APPROVED', confirm=True, review_data={'kind': 'RESEARCH'})
        work.refresh_from_db()
        self.assertEqual(work.status, 'PENDING_REVIEW')
        self.assertEqual(work.current_version_id, version)
        self.assertFalse(ModerationDecision.objects.filter(version_id=version).exists())

    def test_C007_moderator_can_propose_text_for_preexisting_empty_material(self):
        work = self.pending('MATERIAL')
        source = copy.deepcopy(work.current_version.body)
        identity = str(uuid4())
        body = {'type': 'doc', 'content': [{'type': 'paragraph'}]}
        note = {'id': identity, 'text': 'Добавьте вводный абзац', 'resolved': False, 'kind': 'suggestion', 'suggestion': {'from': 1, 'to': 1, 'text': 'Исследовательский вопрос и метод.'}, 'position': {'from': 1, 'to': 1}}
        decide_work(self.moderator, work.pk, work.current_version_id, 'CHANGES_REQUESTED', comment='Оформите как исследование.', confirm=True, review_data={'kind': 'RESEARCH'}, annotated_body=body, annotations=[note])
        work.refresh_from_db()
        self.assertEqual(work.status, 'CHANGES_REQUESTED')
        self.assertEqual(work.draft.annotations, [note])
        self.assertEqual(work.versions.order_by('number').first().body, source)

    def test_material_keeps_comments_pending_without_javascript_and_resolves_only_explicit_choices(self):
        work = self.pending()
        source = work.current_version
        notes = [{'id': str(uuid4()), 'text': 'Проверьте фрагмент ' + str(i), 'resolved': False} for i in range(2)]
        body = copy.deepcopy(source.body)
        body['content'][0]['content'][0]['marks'] = [{'type': 'comment', 'attrs': {'id': note['id']}} for note in notes]
        decide_work(self.moderator, work.pk, source.pk, 'CHANGES_REQUESTED', comment='Уточните материал.', confirm=True, annotated_body=body, annotations=notes)
        work.refresh_from_db()

        def payload(**extra):
            work.refresh_from_db()
            draft = work.draft
            return dict(title=draft.title, abstract=draft.abstract, kind='MATERIAL', keywords=draft.keywords, research_year=draft.research_year, section=draft.section_id, topic='', expected_revision=work.draft_revision, public_author='', document_body=json.dumps(draft.body), document_comments=json.dumps(draft.annotations), metadata_comments='[]', attachments='[]', **extra)
        response = self.client.post(reverse('research:edit', args=[work.pk]), payload(document_plain_mode='1'))
        self.assertEqual(response.status_code, 302)
        work.refresh_from_db()
        self.assertEqual(work.draft.annotations, notes)
        response = self.client.get(reverse('research:edit', args=[work.pk]))
        self.assertContains(response, 'Замечания к прежнему тексту')
        self.assertContains(response, 'name="resolved_document_comment"', count=2)
        response = self.client.post(reverse('research:edit', args=[work.pk]), payload(resolved_document_comment=notes[0]['id']))
        self.assertEqual(response.status_code, 302)
        work.refresh_from_db()
        self.assertEqual([note['resolved'] for note in work.draft.annotations], [True, False])
        with self.assertRaises(ValidationError):
            submit_work(self.student, work.pk, work.draft_revision, True)
        response = self.client.post(reverse('research:edit', args=[work.pk]), payload(resolved_document_comment=notes[1]['id']))
        self.assertEqual(response.status_code, 302)
        work.refresh_from_db()
        self.assertTrue(all((note['resolved'] for note in work.draft.annotations)))
        with self.assertRaises(ValidationError):
            submit_work(self.student, work.pk, work.draft_revision, True)
        decision = ModerationDecision.objects.get(version=source)
        self.assertEqual(decision.annotations, notes)
        source.refresh_from_db()
        self.assertEqual(source.body, support.text_document('Текст исследования'))

class EmptyReviewPositionTests(SimpleTestCase):

    def test_empty_document_normalization_cannot_accept_outside_positions_or_written_content(self):
        source = {'type': 'doc', 'content': []}
        body = {'type': 'doc', 'content': [{'type': 'paragraph'}]}

        def proposal(position):
            return {'id': str(uuid4()), 'text': 'Первый абзац', 'resolved': False, 'kind': 'suggestion', 'suggestion': {'from': position, 'to': position, 'text': 'Введение'}, 'position': {'from': position, 'to': position}}
        self.assertEqual(validate_review(body, [proposal(1)], source)[0], {'type': 'doc', 'content': [{'type': 'paragraph', 'content': []}]})
        for position in (3, 99):
            with self.subTest(position=position), self.assertRaises(ValidationError):
                validate_review(body, [proposal(position)], source)
        with self.assertRaises(ValidationError):
            validate_review(support.text_document('Подмена текста модератором'), [proposal(1)], source)
