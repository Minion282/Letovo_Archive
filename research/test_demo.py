"""Guardrails and reproducibility of the explicit development-only seed."""
from copy import deepcopy
import io
from tempfile import TemporaryDirectory

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import AssignmentEvent, Membership, User
from accounts.services import find_registration_division
from archive.models import ArchiveSettings, Bootstrap, Division, Section, Topic
from research.access import can_moderate, private_works
from research.document import has_document_content, strip_comments
from research.models import Work, WorkDraft, WorkVersion, ModerationDecision, Notification, WorkEvent
from research.services import save_draft
from research.management.commands.seed_demo import (
    ARCHIVE_CODE, DEMO_NAME, DEMO_MARKER, DIVISION_CODES, HUMANITIES_DIVISION,
    MAIN_WORK_TITLE, PASSWORD, RETURNED_WORK_TITLE, SCIENCE_DIVISION,
)


@override_settings(DEBUG=True, DEMO_MODE=True)
class DemoSeedTests(TestCase):
    def setUp(self):
        self.media = TemporaryDirectory()
        self.storage_settings = override_settings(MEDIA_ROOT=self.media.name)
        self.storage_settings.enable()
        self.addCleanup(self.storage_settings.disable)
        self.addCleanup(self.media.cleanup)

    def seed(self):
        output = io.StringIO()
        call_command('seed_demo', noinput=True, stdout=output)
        return output.getvalue()

    def state(self):
        return (
            list(User.objects.order_by('id').values()),
            list(ArchiveSettings.objects.order_by('id').values()),
            list(Division.objects.order_by('id').values()),
            list(Section.objects.order_by('id').values()),
            list(Topic.objects.order_by('id').values()),
            list(Membership.objects.order_by('id').values()),
            list(Work.objects.order_by('id').values()),
            list(WorkDraft.objects.order_by('id').values()),
            list(WorkVersion.objects.order_by('id').values()),
            list(ModerationDecision.objects.order_by('id').values()),
            list(Notification.objects.order_by('id').values()),
            list(WorkEvent.objects.order_by('id').values()),
            list(AssignmentEvent.objects.order_by('id').values()),
            Bootstrap.objects.get(pk=1).closed_at,
        )

    def test_seed_has_two_divisions_three_formats_and_two_revision_cycles(self):
        self.seed()
        self.assertEqual(User.objects.count(), 4)
        self.assertEqual(ArchiveSettings.objects.get(pk=1).name, DEMO_NAME)
        self.assertEqual(set(Division.objects.values_list('name', flat=True)), {HUMANITIES_DIVISION, SCIENCE_DIVISION})
        self.assertEqual(Work.objects.filter(status=Work.Status.PUBLISHED).count(), 3)
        self.assertEqual(Work.objects.count(), 4)
        for model in (Division, Section, Topic):
            self.assertTrue(all(description.strip() for description in model.objects.values_list('description', flat=True)))
        curator = User.objects.get(role='CURATOR')
        student = User.objects.get(role='STUDENT')
        self.assertTrue(curator.check_password(PASSWORD))
        self.assertEqual(Bootstrap.objects.get(pk=1).curator_id, curator.id)
        self.assertEqual(Membership.objects.filter(user=student).count(), 2)
        student_work = Work.objects.get(owner=student, current_version__title=MAIN_WORK_TITLE)
        self.assertEqual(student_work.division.name, HUMANITIES_DIVISION)
        self.assertEqual(student_work.current_version.number, 4)
        self.assertEqual(student_work.published_version.mime_type, 'application/pdf')
        self.assertEqual(list(student_work.versions.order_by('number').values_list('original_name', flat=True)), ['fictional-research.pptx', 'fictional-research.docx', 'fictional-research.pdf', 'fictional-research.pdf'])
        self.assertEqual(ModerationDecision.objects.filter(version__work=student_work).count(), 3)
        self.assertEqual(Notification.objects.filter(user=student).count(), 4)
        self.assertEqual(set(Work.objects.filter(status=Work.Status.PUBLISHED).values_list('published_version__mime_type', flat=True)), {'application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'application/vnd.openxmlformats-officedocument.presentationml.presentation'})
        for version in WorkVersion.objects.all():
            self.assertTrue(has_document_content(version.body))
            self.assertEqual(strip_comments(version.body), version.body)
            if version.main_file:
                self.assertTrue(version.main_file.storage.exists(version.main_file.name))

    def test_repeat_does_not_duplicate_or_rewrite_any_seeded_state(self):
        self.seed()
        before = self.state()
        output = self.seed()
        self.assertIn('уже подготовлена', output)
        self.assertEqual(before, self.state())
        self.assertNotIn(PASSWORD, output)
        for code in DIVISION_CODES.values():
            self.assertNotIn(code, output)

    def test_division_assignments_approval_and_private_access_are_independent(self):
        self.seed()
        student = User.objects.get(role='STUDENT')
        first = Division.objects.get(name=HUMANITIES_DIVISION)
        second = Division.objects.get(name=SCIENCE_DIVISION)
        first_membership = Membership.objects.get(user=student, division=first)
        second_membership = Membership.objects.get(user=student, division=second)
        first_moderator = first_membership.assigned_moderator
        second_moderator = second_membership.assigned_moderator
        self.assertNotEqual(first_moderator.pk, second_moderator.pk)
        for membership in (first_membership, second_membership):
            self.assertEqual(Membership.objects.get(user=membership.assigned_moderator, division=membership.division).moderator_status, User.ModeratorStatus.APPROVED)
            self.assertEqual(AssignmentEvent.objects.filter(student=student, division=membership.division, moderator=membership.assigned_moderator).count(), 1)
        main = Work.objects.get(owner=student, division=first)
        returned = Work.objects.get(owner=student, division=second)
        self.assertTrue(can_moderate(first_moderator, main))
        self.assertFalse(can_moderate(first_moderator, returned))
        self.assertTrue(can_moderate(second_moderator, returned))
        self.assertFalse(can_moderate(second_moderator, main))
        self.assertTrue(private_works(first_moderator).filter(pk=main.pk).exists())
        self.assertFalse(private_works(first_moderator).filter(pk=returned.pk).exists())
        self.assertTrue(private_works(second_moderator).filter(pk=returned.pk).exists())

    def test_text_only_return_retains_highlight_and_original_snapshot(self):
        self.seed()
        returned = Work.objects.get(current_version__title=RETURNED_WORK_TITLE)
        self.assertEqual(returned.status, Work.Status.CHANGES_REQUESTED)
        self.assertFalse(returned.current_version.main_file)
        self.assertTrue(has_document_content(returned.current_version.body))
        decision = ModerationDecision.objects.get(version=returned.current_version)
        self.assertEqual(len(decision.annotations), 1)
        self.assertFalse(decision.annotations[0]['resolved'])
        self.assertNotEqual(decision.annotated_body, returned.current_version.body)
        self.assertEqual(strip_comments(decision.annotated_body), returned.current_version.body)
        self.assertEqual(returned.draft.body, decision.annotated_body)
        self.assertEqual(returned.draft.annotations, decision.annotations)
        original = deepcopy(decision.annotated_body)
        save_draft(returned.owner, returned.pk, {
            'body': {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Локальные правки черновика не меняют проверенную копию.'}]}]},
            'annotations': [dict(item, resolved=True) for item in decision.annotations],
        }, expected_revision=returned.draft_revision)
        decision.refresh_from_db()
        self.assertEqual(decision.annotated_body, original)
        self.assertEqual(strip_comments(original), returned.current_version.body)

    def test_codes_are_per_division_and_repeat_preserves_rotated_code(self):
        self.seed()
        first = Division.objects.get(name=HUMANITIES_DIVISION)
        second = Division.objects.get(name=SCIENCE_DIVISION)
        self.assertEqual(find_registration_division(DIVISION_CODES[HUMANITIES_DIVISION]).pk, first.pk)
        self.assertEqual(find_registration_division(DIVISION_CODES[SCIENCE_DIVISION]).pk, second.pk)
        with self.assertRaises(ValidationError):
            find_registration_division(ARCHIVE_CODE)
        changed_code = 'Changed-Demo-2027-Only-This-Division'
        first.set_registration_code(changed_code)
        first.save(update_fields=['registration_code_hash'])
        before = self.state()
        self.seed()
        self.assertEqual(before, self.state())
        with self.assertRaises(ValidationError):
            find_registration_division(DIVISION_CODES[HUMANITIES_DIVISION])
        self.assertEqual(find_registration_division(changed_code).pk, first.pk)
        self.assertEqual(find_registration_division(DIVISION_CODES[SCIENCE_DIVISION]).pk, second.pk)

    def test_refuses_an_existing_curator_without_replacing_or_modifying_it(self):
        curator = User.objects.create_user('existing@example.test', PASSWORD, role=User.Role.CURATOR, full_name='Существующий куратор')
        bootstrap = Bootstrap.objects.get(pk=1)
        bootstrap.curator = curator
        bootstrap.closed_at = timezone.now()
        bootstrap.save(update_fields=['curator', 'closed_at'])
        closed_at = bootstrap.closed_at
        with self.assertRaises(CommandError):
            self.seed()
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(Bootstrap.objects.get(pk=1).closed_at, closed_at)
        self.assertFalse(ArchiveSettings.objects.exists())
        self.assertFalse(Division.objects.exists())

    def test_refuses_old_demo_marker_without_resetting_its_data(self):
        self.seed()
        config = ArchiveSettings.objects.get(pk=1)
        config.about = config.about.replace(DEMO_MARKER, 'Локальная демонстрация seed_demo:v1.')
        config.save(update_fields=['about'])
        before = self.state()
        with self.assertRaises(CommandError):
            self.seed()
        self.assertEqual(before, self.state())

    @override_settings(DEBUG=False)
    def test_refuses_production_even_with_demo_flag(self):
        with self.assertRaises(CommandError):
            self.seed()
        self.assertFalse(User.objects.exists())
        self.assertIsNone(Bootstrap.objects.get(pk=1).closed_at)

    @override_settings(DEMO_MODE=False)
    def test_requires_explicit_demo_mode(self):
        with self.assertRaises(CommandError):
            self.seed()
        self.assertFalse(User.objects.exists())

    def test_requires_explicit_noninteractive_switch(self):
        with self.assertRaises(CommandError):
            call_command('seed_demo', stdout=io.StringIO())
        self.assertFalse(User.objects.exists())
