"""Persisted undo of suggestions must not alter or bypass the review."""
import copy
import json

from django.core.exceptions import ValidationError
from django.http import Http404
from django.test import TestCase
from django.urls import reverse
from uuid import uuid4

from . import test_document as support
from .models import ModerationDecision, Work
from .services import decide_work, save_draft, submit_work
from . import test_suggestions_v17 as suggestion_support


class SuggestionUndoTests(TestCase):
    setUp = support.DocumentWorkflowTests.setUp
    pending = suggestion_support.SuggestionWorkflowTests.pending
    returned = suggestion_support.SuggestionWorkflowTests.returned

    def accepted(self):
        work, note = self.returned()
        source = copy.deepcopy(work.current_version.body)
        work = save_draft(self.student, work.pk, {
            'body': support.text_document('Уточнённый текст'),
            'annotations': [{**note, 'resolved': True}],
        }, work.draft_revision)
        return work, note, source

    def test_saved_accept_undo_and_redo_preserve_review_and_submission_guard(self):
        work, note, source = self.accepted()
        work = save_draft(self.student, work.pk, {
            'body': source, 'annotations': [note],
        }, work.draft_revision)
        self.assertEqual(work.draft.body, source)
        self.assertEqual(work.draft.annotations, [note])
        with self.assertRaises(ValidationError) as error:
            submit_work(self.student, work.pk, work.draft_revision, True)
        self.assertEqual(error.exception.code, 'unresolved_comments')
        work.refresh_from_db()
        self.assertEqual(work.status, Work.Status.CHANGES_REQUESTED)
        decision = ModerationDecision.objects.get(version=work.current_version)
        self.assertEqual(decision.annotated_body, source)
        self.assertEqual(decision.annotations, [note])
        work = save_draft(self.student, work.pk, {
            'body': support.text_document('Уточнённый текст'),
            'annotations': [{**note, 'resolved': True}],
        }, work.draft_revision)
        submit_work(self.student, work.pk, work.draft_revision, True)
        work.refresh_from_db()
        self.assertEqual(work.status, Work.Status.PENDING_REVIEW)
        self.assertEqual(work.versions.count(), 2)
        decision.refresh_from_db()
        self.assertEqual(decision.annotations, [note])

    def test_reopening_cannot_rewrite_remove_or_replace_the_source_proposal(self):
        work, note, source = self.accepted()
        cases = [[], [{**note, 'text': 'Подменено'}], [{**note, 'kind': 'unknown'}]]
        for field, value in [('text', 'Подмена'), ('from', 2), ('to', 10)]:
            changed = copy.deepcopy(note)
            changed['suggestion'][field] = value
            cases.append([changed])
        for annotations in cases:
            with self.subTest(annotations=annotations), self.assertRaises(ValidationError):
                save_draft(self.student, work.pk, {
                    'body': source, 'annotations': annotations,
                }, work.draft_revision)
        work.refresh_from_db()
        self.assertTrue(work.draft.annotations[0]['resolved'])
        self.assertEqual(work.draft.body, support.text_document('Уточнённый текст'))

    def test_reopened_working_range_must_fit_body_and_utf16_boundaries(self):
        work, note, source = self.accepted()
        for position in ({'from': 999, 'to': 999}, {'from': 3, 'to': 3}):
            reopened = {**note, 'position': position}
            with self.subTest(position=position), self.assertRaises(ValidationError):
                save_draft(self.student, work.pk, {
                    'body': support.text_document('А😀Б'), 'annotations': [reopened],
                }, work.draft_revision)
        reopened = {**note, 'position': {'from': 2, 'to': 4}}
        work = save_draft(self.student, work.pk, {
            'body': support.text_document('А😀Б'), 'annotations': [reopened],
        }, work.draft_revision)
        self.assertEqual(work.draft.annotations[0]['position'], {'from': 2, 'to': 4})
        self.assertEqual(work.draft.annotations[0]['suggestion'], note['suggestion'])

    def test_undo_keeps_revision_and_ownership_checks(self):
        work, note, source = self.accepted()
        payload = {'body': source, 'annotations': [note]}
        with self.assertRaises(Http404):
            save_draft(self.other, work.pk, payload, work.draft_revision)
        with self.assertRaises(ValidationError) as error:
            save_draft(self.student, work.pk, payload, work.draft_revision - 1)
        self.assertEqual(error.exception.code, 'stale_revision')
        work.refresh_from_db()
        self.assertTrue(work.draft.annotations[0]['resolved'])

    def test_a_resolved_proposal_cannot_silently_change_its_historical_position(self):
        work, note, source = self.accepted()
        changed = {**note, 'resolved': True, 'position': {'from': 2, 'to': 5}}
        with self.assertRaises(ValidationError):
            save_draft(self.student, work.pk, {'annotations': [changed]}, work.draft_revision)

    def test_suggestion_undo_does_not_allow_reopening_ordinary_resolved_comments(self):
        work = self.pending()
        note = {'id': str(uuid4()), 'text': 'Уточните источник.', 'resolved': False}
        annotated = support.text_document('Исходный текст', [
            {'type': 'comment', 'attrs': {'id': note['id']}},
        ])
        decide_work(self.moderator, work.pk, work.current_version_id, 'CHANGES_REQUESTED',
                    comment='Уточните источник.', confirm=True,
                    annotated_body=annotated, annotations=[note])
        work.refresh_from_db()
        work = save_draft(self.student, work.pk, {
            'body': work.current_version.body,
            'annotations': [{**note, 'resolved': True}],
        }, work.draft_revision)
        with self.assertRaises(ValidationError):
            save_draft(self.student, work.pk, {'body': annotated, 'annotations': [note]},
                       work.draft_revision)

    def test_deleted_comment_fragment_can_autosave_but_still_blocks_submission(self):
        work = self.pending()
        source = copy.deepcopy(work.current_version.body)
        note = {'id': str(uuid4()), 'text': 'Перепишите фрагмент.', 'resolved': False}
        annotated = support.text_document('Исходный текст', [
            {'type': 'comment', 'attrs': {'id': note['id']}},
        ])
        decide_work(self.moderator, work.pk, work.current_version_id, 'CHANGES_REQUESTED',
                    comment='Перепишите фрагмент.', confirm=True,
                    annotated_body=annotated, annotations=[note])
        work.refresh_from_db()
        payload = {
            'title': work.draft.title, 'abstract': work.draft.abstract,
            'kind': 'RESEARCH', 'research_year': 2008,
            'section': self.section.pk, 'keywords': 'история',
            'expected_revision': work.draft_revision,
            'document_body': json.dumps(support.text_document('Исправленный текст')),
            'document_comments': json.dumps([note]),
        }
        response = self.client.post(reverse('research:autosave', args=[work.pk]), payload)
        self.assertEqual(response.status_code, 200, response.content)
        work.refresh_from_db()
        self.assertEqual(work.draft.body, support.text_document('Исправленный текст'))
        self.assertEqual(work.draft.annotations, [note])
        self.assertEqual(self.client.get(reverse('research:edit', args=[work.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('research:detail', args=[work.pk])).status_code, 200)
        with self.assertRaises(ValidationError) as error:
            submit_work(self.student, work.pk, work.draft_revision, True)
        self.assertEqual(error.exception.code, 'unresolved_comments')
        decision = ModerationDecision.objects.get(version=work.current_version)
        self.assertEqual(decision.annotated_body, annotated)
        self.assertEqual(decision.annotations, [note])
        work.current_version.refresh_from_db()
        self.assertEqual(work.current_version.body, source)
