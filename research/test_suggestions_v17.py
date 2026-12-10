"""Proposals never mutate review copies and require author confirmation."""
import copy
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .document import clean_annotations, clean_document, strip_comments, validate_review
from .models import ModerationDecision
from .services import decide_work, restore_reviewed_document, save_draft, submit_work
from .suggestions import annotation_quote, document_positions
from . import test_document as support


def proposal(start=1, end=1, text='Предлагаемая вставка'):
    return {'id': str(uuid4()), 'text': 'Предложение правки', 'resolved': False,
            'kind': 'suggestion', 'suggestion': {'from': start, 'to': end, 'text': text},
            'position': {'from': start, 'to': end}}


class SuggestionValidationTests(SimpleTestCase):
    def test_zero_length_insert_and_selected_delete_are_annotations_only(self):
        source = support.text_document('Исходный текст')
        for note in (proposal(), proposal(1, 9, 'Замена'), proposal(1, 9, '')):
            with self.subTest(note=note):
                body, notes = validate_review(source, [note], source)
                self.assertEqual(body, clean_document(source))
                self.assertEqual(notes, [note])
                self.assertEqual(strip_comments(body), clean_document(source))
        self.assertEqual(annotation_quote(source, proposal()), 'Вставка текста')
        self.assertEqual(annotation_quote(source, proposal(1, 9)), 'Исходный')

    def test_positions_follow_utf16_and_cannot_split_surrogate_pairs(self):
        source = support.text_document('А😀Б')
        size, boundaries = document_positions(source)
        self.assertEqual(size, 6)
        self.assertEqual(boundaries, {0, 1, 2, 4, 5, 6})
        self.assertEqual(validate_review(source, [proposal(2, 4, '🙂')], source)[0], source)
        self.assertEqual(annotation_quote(source, proposal(2, 4)), '😀')
        for start, end in [(3, 3), (2, 3), (6, 7), (99, 99)]:
            with self.subTest(start=start, end=end), self.assertRaises(ValidationError):
                validate_review(source, [proposal(start, end)], source)

    def test_proposal_shape_controls_and_unknown_properties_are_rejected(self):
        source = support.text_document('Текст')
        invalid = [proposal(1, 1, ''), proposal(1, 2, 'x' * 3001), proposal(1, 2, '\x00'),
                   proposal(True, 2), proposal(3, 2), proposal(-1, 2), proposal(1, 2, '\ud800')]
        foreign = proposal(); foreign['suggestion']['html'] = '<script>bad()</script>'; invalid.append(foreign)
        foreign = proposal(); foreign['position']['extra'] = 1; invalid.append(foreign)
        foreign = proposal(); foreign.pop('kind'); invalid.append(foreign)
        foreign = proposal(); foreign['kind'] = 'unknown'; invalid.append(foreign)
        for note in invalid:
            with self.subTest(note=repr(note)), self.assertRaises(ValidationError):
                validate_review(source, [note], source)
        # Plain text is allowed to contain angle brackets. It is never HTML.
        note = proposal(1, 1, '<img onerror="alert(1)">')
        self.assertEqual(validate_review(source, [note], source)[1][0]['suggestion']['text'], note['suggestion']['text'])

    def test_review_positions_cannot_be_moved_while_draft_positions_can_map(self):
        source = support.text_document('Исходный текст')
        note = proposal(1, 4)
        note['position'] = {'from': 3, 'to': 6}
        with self.assertRaises(ValidationError):
            validate_review(source, [note], source)
        self.assertEqual(clean_document(source, annotations=[note]), source)
        note['resolved'] = True
        note['position'] = {'from': 999, 'to': 999}
        self.assertEqual(clean_document(source, annotations=[note]), source)

    def test_regular_comments_keep_existing_shape_and_id_uniqueness(self):
        normal = {'id': str(uuid4()), 'text': ' Уточните источник ', 'resolved': False}
        self.assertEqual(clean_annotations([normal])[0]['text'], 'Уточните источник')
        note = proposal()
        with self.assertRaises(ValidationError):
            clean_annotations([note, note])


class SuggestionWorkflowTests(TestCase):
    setUp = support.DocumentWorkflowTests.setUp

    def pending(self):
        work = save_draft(self.student, None, dict(division=self.division, title='Работа с предложениями',
            abstract='Аннотация исследования', keywords='история', kind='RESEARCH', research_year=2008,
            section=self.section, topic=None, public_author='', body=support.text_document('Исходный текст'), annotations=[]))
        submit_work(self.student, work.pk, work.draft_revision, True)
        work.refresh_from_db()
        return work

    def returned(self):
        work = self.pending()
        note = proposal(1, 9, 'Уточнённый')
        decide_work(self.moderator, work.pk, work.current_version_id, 'CHANGES_REQUESTED',
                    comment='Подтвердите предложенную правку.', confirm=True,
                    annotated_body=work.current_version.body, annotations=[note])
        work.refresh_from_db()
        return work, note

    def test_pending_proposal_blocks_submission_and_acceptance_preserves_review_copy(self):
        work, note = self.returned()
        source = work.current_version
        decision = ModerationDecision.objects.get(version=source)
        with self.assertRaises(ValidationError):
            submit_work(self.student, work.pk, work.draft_revision, True)
        accepted = dict(copy.deepcopy(note), resolved=True)
        save_draft(self.student, work.pk, {'body': support.text_document('Уточнённый текст'), 'annotations': [accepted]}, work.draft_revision)
        work.refresh_from_db()
        self.assertEqual(work.draft.annotations[0]['resolved'], True)
        source.refresh_from_db(); decision.refresh_from_db()
        self.assertEqual(source.body, support.text_document('Исходный текст'))
        self.assertEqual(decision.annotations, [note])
        self.assertEqual(decision.annotated_body, source.body)
        restore_reviewed_document(self.student, work.pk, source.pk, work.draft_revision, True)
        work.refresh_from_db()
        self.assertEqual(work.draft.body, source.body)
        self.assertEqual(work.draft.annotations, [note])
        with self.assertRaises(ValidationError):
            submit_work(self.student, work.pk, work.draft_revision, True)

    def test_mapped_anchor_and_confirmation_can_be_saved_together(self):
        work, note = self.returned()
        note['position'] = {'from': 3, 'to': 11}
        note['resolved'] = True
        save_draft(self.student, work.pk, {'body': support.text_document('А Уточнённый текст'), 'annotations': [note]}, work.draft_revision)
        work.refresh_from_db()
        self.assertTrue(work.draft.annotations[0]['resolved'])
        submit_work(self.student, work.pk, work.draft_revision, True)
        work.refresh_from_db()
        decide_work(self.moderator, work.pk, work.current_version_id, 'APPROVED', confirm=True)
        page = self.other_client.get(reverse('research:public_detail', args=[work.pk]))
        self.assertContains(page, 'А Уточнённый текст')
        self.assertNotContains(page, 'Предложение правки')
        self.assertNotContains(page, 'data-suggestion-card')

    def test_student_cannot_drop_rewrite_or_reanchor_proposal_source(self):
        work, note = self.returned()
        changes = [[], [{**note, 'text': 'Подмена'}], [{**note, 'kind': 'unknown'}]]
        for field, value in [('text', 'Подмена'), ('from', 2), ('to', 10)]:
            changed = copy.deepcopy(note); changed['suggestion'][field] = value; changes.append([changed])
        for incoming in changes:
            with self.subTest(incoming=incoming), self.assertRaises(ValidationError):
                save_draft(self.student, work.pk, {'annotations': incoming}, work.draft_revision)
        work.refresh_from_db()
        self.assertEqual(work.draft.annotations, [note])

    def test_approval_or_rejection_cannot_silently_discard_proposals(self):
        work = self.pending(); source = work.current_version
        for action in ['APPROVED', 'REJECTED']:
            with self.subTest(action=action), self.assertRaises(ValidationError):
                decide_work(self.moderator, work.pk, source.pk, action, comment='Причина', confirm=True,
                            annotated_body=source.body, annotations=[proposal()])
        work.refresh_from_db()
        self.assertEqual(work.status, 'PENDING_REVIEW')
        self.assertFalse(ModerationDecision.objects.filter(version=source).exists())
