"""Upgrade a populated V1.1 schema and retain account IDs and review assignment."""
from django.contrib.auth.hashers import check_password, make_password
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings
from django.utils import timezone


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MembershipUpgradeTests(TransactionTestCase):
    migrate_from = [
        ('accounts', '0002_curator_immutable'),
        ('archive', '0003_alter_section_options_alter_topic_options_and_more'),
        ('research', '0003_research_year_and_recall'),
    ]

    def setUp(self):
        super().setUp()
        executor = MigrationExecutor(connection)
        self.latest_targets = executor.loader.graph.leaf_nodes()
        executor.migrate(self.migrate_from)
        self.old_apps = executor.loader.project_state(self.migrate_from).apps

    def tearDown(self):
        MigrationExecutor(connection).migrate(self.latest_targets)
        super().tearDown()

    def test_upgrade_copies_memberships_assignments_audit_and_curator_closure(self):
        User = self.old_apps.get_model('accounts', 'User')
        Bootstrap = self.old_apps.get_model('archive', 'Bootstrap')
        ArchiveSettings = self.old_apps.get_model('archive', 'ArchiveSettings')
        AssignmentEvent = self.old_apps.get_model('accounts', 'AssignmentEvent')
        Work = self.old_apps.get_model('research', 'Work')
        curator = User.objects.create(email='curator@example.test', full_name='Куратор прежней версии', password=make_password('MigrationSecret-872!'), role='CURATOR')
        closure = timezone.now()
        bootstrap, _ = Bootstrap.objects.get_or_create(pk=1)
        bootstrap.curator_id = curator.pk
        bootstrap.closed_at = closure
        bootstrap.save(update_fields=['curator', 'closed_at'])
        code_hash = make_password('LegacyDivisionCode-853!')
        ArchiveSettings.objects.create(pk=1, name='Прежний архив', description='Описание прежнего архива', organization='Вымышленная школа', about='Тест обновления', registration_code_hash=code_hash)
        moderator = User.objects.create(email='mod@example.test', full_name='Модератор прежней версии', password=make_password('ModeratorSecret-163!'), role='MODERATOR', moderator_status='APPROVED', application_comment='Прежнее одобрение', application_decided_by_id=curator.pk, application_decided_at=closure)
        rejected = User.objects.create(email='rejected@example.test', full_name='Отклонённый кандидат', password=make_password('CandidateSecret-946!'), role='MODERATOR', moderator_status='REJECTED', is_active=False, application_comment='Прежний отказ', application_decided_by_id=curator.pk, application_decided_at=closure)
        student = User.objects.create(email='student@example.test', full_name='Ученик прежней версии', password=make_password('StudentSecret-275!'), school_class='10А', role='STUDENT', assigned_moderator_id=moderator.pk)
        event = AssignmentEvent.objects.create(student_id=student.pk, moderator_id=moderator.pk, actor_id=curator.pk)
        work = Work.objects.create(owner_id=student.pk)
        executor = MigrationExecutor(connection)
        executor.migrate(self.latest_targets)
        apps = executor.loader.project_state(self.latest_targets).apps
        Membership = apps.get_model('accounts', 'Membership')
        Division = apps.get_model('archive', 'Division')
        NewBootstrap = apps.get_model('archive', 'Bootstrap')
        NewUser = apps.get_model('accounts', 'User')
        NewEvent = apps.get_model('accounts', 'AssignmentEvent')
        NewWork = apps.get_model('research', 'Work')
        division = Division.objects.get()
        self.assertEqual(Membership.objects.count(), 3)
        self.assertFalse(Membership.objects.filter(user_id=curator.pk).exists())
        pupil_membership = Membership.objects.get(user_id=student.pk, division_id=division.pk)
        self.assertEqual(pupil_membership.assigned_moderator_id, moderator.pk)
        moderator_membership = Membership.objects.get(user_id=moderator.pk, division_id=division.pk)
        self.assertEqual(moderator_membership.moderator_status, 'APPROVED')
        self.assertEqual(moderator_membership.application_comment, 'Прежнее одобрение')
        self.assertEqual(moderator_membership.application_decided_by_id, curator.pk)
        self.assertEqual(moderator_membership.application_decided_at, closure)
        self.assertEqual(Membership.objects.get(user_id=rejected.pk).moderator_status, 'REJECTED')
        self.assertFalse(NewUser.objects.get(pk=rejected.pk).is_active)
        self.assertEqual(NewEvent.objects.get(pk=event.pk).division_id, division.pk)
        self.assertEqual(NewWork.objects.get(pk=work.pk).division_id, division.pk)
        self.assertTrue(check_password('LegacyDivisionCode-853!', division.registration_code_hash))
        self.assertEqual(NewBootstrap.objects.get(pk=1).curator_id, curator.pk)
        self.assertEqual(NewBootstrap.objects.get(pk=1).closed_at, closure)
        self.assertEqual(NewUser.objects.filter(role='CURATOR').count(), 1)
        self.assertTrue(check_password('MigrationSecret-872!', NewUser.objects.get(pk=curator.pk).password))
