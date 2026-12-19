from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from unittest.mock import patch
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, close_old_connections, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from archive.models import ArchiveSettings, Bootstrap, Division
from .models import AssignmentEvent, Membership, User
from .scope import approved_moderator_for

TEST_SETTINGS = {'PASSWORD_HASHERS': ['django.contrib.auth.hashers.MD5PasswordHasher'], 'SETUP_TOKEN': 'a-test-setup-token-that-is-not-a-real-secret'}
PASSWORD = 'ArchiveTest-739!'


def curator_data(email='curator@example.test'):
    return {'full_name': 'Тестовый Куратор', 'email': email, 'password1': PASSWORD, 'password2': PASSWORD, 'setup_token': TEST_SETTINGS['SETUP_TOKEN']}


def configure_archive():
    config = ArchiveSettings(name='Тестовый архив', description='Описание', organization='Вымышленная школа', about='Тестовые материалы')
    config.set_registration_code('ArchiveCode-758!')
    config.save()
    division = Division(name='Тестовый раздел', description='Описание тестового раздела')
    division.set_registration_code('ArchiveCode-758!')
    division.save()
    return config


def registration_data(email='pupil@example.test'):
    return {'full_name': 'Ученик Тестовый', 'email': email, 'school_class': '10А', 'password1': PASSWORD, 'password2': PASSWORD, 'archive_code': 'ArchiveCode-758!'}


@override_settings(**TEST_SETTINGS)
class AccountHTTPTests(TestCase):
    def test_initial_routes_and_invalid_attempt_preserve_registration(self):
        self.assertEqual(self.client.get(reverse('accounts:register_choice')).status_code, 404)
        self.assertEqual(self.client.get(reverse('accounts:curator_register')).status_code, 200)
        data = curator_data()
        data['setup_token'] = 'incorrect'
        response = self.client.post(reverse('accounts:curator_register'), data)
        self.assertContains(response, 'Неверный установочный токен')
        self.assertNotContains(response, 'value="incorrect"')
        self.assertFalse(Bootstrap.objects.get(pk=1).closed_at)
        self.assertFalse(User.objects.exists())
        self.assertEqual(self.client.post(reverse('accounts:curator_register'), curator_data()).status_code, 302)
        bootstrap = Bootstrap.objects.get(pk=1)
        self.assertIsNotNone(bootstrap.closed_at)
        self.assertEqual(User.objects.filter(role=User.Role.CURATOR).count(), 1)
        self.assertEqual(bootstrap.curator_id, User.objects.get().pk)
        visitor = Client()
        for method in [visitor.get, visitor.post]:
            self.assertEqual(method(reverse('accounts:curator_register'), curator_data('another@example.test')).status_code, 404)
        self.client.post(reverse('accounts:logout'))
        with override_settings(SETUP_TOKEN='rotated-secret'):
            self.assertEqual(visitor.get(reverse('accounts:curator_register')).status_code, 404)
        self.assertEqual(visitor.post(reverse('accounts:login'), {'username': 'CURATOR@EXAMPLE.TEST', 'password': PASSWORD}).status_code, 302)
        self.assertRedirects(visitor.get(reverse('accounts:dashboard')), reverse('archive:settings'), fetch_redirect_response=False)

    @override_settings(SETUP_TOKEN='')
    def test_setup_token_is_required(self):
        response = self.client.get(reverse('accounts:curator_register'))
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, 'Требуется установочный токен', status_code=503)
        self.assertEqual(User.objects.count(), 0)

    def set_up_configured(self):
        self.client.post(reverse('accounts:curator_register'), curator_data())
        self.curator = User.objects.get(role=User.Role.CURATOR)
        self.config = configure_archive()
        self.division = Division.objects.first()
        self.client.post(reverse('accounts:logout'))

    def test_student_registration_validation_case_normalization_and_roles(self):
        self.set_up_configured()
        data = registration_data()
        data['archive_code'] = 'wrong-code'
        self.assertContains(self.client.post(reverse('accounts:register', args=['student']), data), 'Код раздела недействителен')
        data = registration_data()
        data['password2'] = 'mismatch'
        self.assertEqual(self.client.post(reverse('accounts:register', args=['student']), data).status_code, 200)
        self.assertEqual(User.objects.count(), 1)
        data = registration_data()
        data['school_class'] = ''
        self.assertEqual(self.client.post(reverse('accounts:register', args=['student']), data).status_code, 200)
        self.assertEqual(User.objects.count(), 1)
        data = registration_data('PUPIL@EXAMPLE.TEST')
        data.update({'role': 'CURATOR', 'moderator_status': 'APPROVED', 'is_superuser': '1'})
        self.assertEqual(self.client.post(reverse('accounts:register', args=['student']), data).status_code, 302)
        pupil = User.objects.get(email='pupil@example.test')
        self.assertEqual(pupil.role, User.Role.STUDENT)
        self.assertFalse(pupil.is_superuser)
        self.assertEqual(pupil.school_class, '10А')
        self.client.post(reverse('accounts:logout'))
        response = self.client.post(reverse('accounts:register', args=['moderator']), registration_data('Pupil@example.test'))
        self.assertContains(response, 'уже существует')
        self.assertEqual(User.objects.count(), 2)

    def test_moderator_application_assignment_deactivation_and_rotated_code(self):
        self.set_up_configured()
        self.client.post(reverse('accounts:register', args=['moderator']), registration_data('mod@example.test'))
        moderator = User.objects.get(email='mod@example.test')
        membership = Membership.objects.get(user=moderator, division=self.division)
        self.assertEqual(membership.moderator_status, User.ModeratorStatus.PENDING)
        self.assertContains(self.client.get(reverse('accounts:dashboard')), 'ещё рассматривает')
        self.assertEqual(self.client.get(reverse('accounts:users')).status_code, 403)
        self.client.force_login(self.curator)
        self.client.post(reverse('accounts:application', args=[moderator.pk]), {'decision': 'APPROVED', 'comment': 'Добро пожаловать'})
        moderator.refresh_from_db()
        membership.refresh_from_db()
        self.assertTrue(approved_moderator_for(moderator, self.division))
        self.assertEqual(membership.application_decided_by_id, self.curator.pk)
        self.client.post(reverse('accounts:application', args=[moderator.pk]), {'decision': 'REJECTED'})
        moderator.refresh_from_db()
        membership.refresh_from_db()
        self.assertEqual(membership.moderator_status, 'APPROVED')
        pupil = User.objects.create_user('pupil@example.test', PASSWORD, full_name='Ученик', school_class='Year 12')
        pupil_membership = Membership.objects.create(user=pupil, division=self.division)
        student_client = Client()
        student_client.force_login(pupil)
        student_client.post(reverse('accounts:moderator_request', args=[self.division.pk]), {
            'title': 'Работа ученика', 'abstract': 'Аннотация для подбора модератора',
        })
        from archive.models import Section
        from research.models import Work, WorkDraft
        category = Section.objects.create(division=self.division, name='Работы', description='Категория для назначения')
        work = Work.objects.create(owner=pupil, division=self.division)
        WorkDraft.objects.create(work=work, title='Работа ученика', section=category)
        self.client.post(reverse('accounts:assignment', args=[pupil.pk]), {'moderator': moderator.pk, 'work': work.pk})
        pupil.refresh_from_db()
        pupil_membership.refresh_from_db()
        self.assertEqual(pupil_membership.assigned_moderator_id, moderator.pk)
        self.assertEqual(AssignmentEvent.objects.count(), 1)
        self.client.post(reverse('accounts:assignment', args=[pupil.pk]), {'moderator': moderator.pk, 'work': work.pk})
        self.assertEqual(AssignmentEvent.objects.count(), 1)
        self.client.post(reverse('accounts:toggle_active', args=[moderator.pk]))
        moderator.refresh_from_db()
        self.assertTrue(moderator.is_active)
        stale_session = Client()
        stale_session.force_login(pupil)
        self.client.post(reverse('accounts:toggle_active', args=[pupil.pk]))
        self.assertEqual(stale_session.get(reverse('accounts:dashboard')).status_code, 302)
        self.division.set_registration_code('FreshArchiveCode-923!')
        self.division.save()
        fresh = Client()
        self.assertContains(fresh.post(reverse('accounts:register', args=['student']), registration_data('new@example.test')), 'Код раздела недействителен')
        self.assertEqual(fresh.post(reverse('accounts:login'), {'username': 'mod@example.test', 'password': PASSWORD}).status_code, 302)

    def test_rejection_deletes_a_new_moderator_account_and_its_access(self):
        self.set_up_configured()
        self.client.post(reverse('accounts:register', args=['moderator']), registration_data('candidate@example.test'))
        candidate = User.objects.get(email='candidate@example.test')
        candidate_id = candidate.pk
        self.client.force_login(self.curator)
        response = self.client.post(reverse('accounts:application', args=[candidate_id]), {'decision': 'REJECTED', 'comment': '<script>personal</script>'})
        self.assertRedirects(response, reverse('accounts:users'), fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(pk=candidate_id).exists())
        self.assertFalse(Membership.objects.filter(user_id=candidate_id).exists())
        visitor = Client()
        self.assertEqual(visitor.post(reverse('accounts:login'), {'username': candidate.email, 'password': PASSWORD}).status_code, 200)
        self.assertNotContains(visitor.get('/'), 'personal')

    def test_post_only_csrf_and_password_change(self):
        self.set_up_configured()
        self.client.force_login(self.curator)
        self.assertEqual(self.client.get(reverse('accounts:logout')).status_code, 405)
        self.assertEqual(self.client.get(reverse('accounts:toggle_active', args=[self.curator.pk])).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        self.assertEqual(csrf_client.post(reverse('accounts:login'), {'username': 'curator@example.test', 'password': PASSWORD}).status_code, 403)
        self.assertEqual(self.client.post(reverse('accounts:password_change'), {'old_password': PASSWORD, 'new_password1': 'NewArchiveSecret-825!', 'new_password2': 'NewArchiveSecret-825!'}).status_code, 302)
        self.curator.refresh_from_db()
        self.assertTrue(self.curator.check_password('NewArchiveSecret-825!'))
        self.assertEqual(self.client.get(reverse('accounts:users')).status_code, 200)

    def test_curator_database_and_recovery_guards(self):
        self.set_up_configured()
        bootstrap = Bootstrap.objects.get(pk=1)
        original_time = bootstrap.closed_at
        self.client.force_login(self.curator)
        self.client.post(reverse('accounts:toggle_active', args=[self.curator.pk]))
        self.curator.refresh_from_db()
        self.assertTrue(self.curator.is_active)
        with self.assertRaises(ValidationError):
            self.curator.delete()
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                User.objects.create_user('second@example.test', PASSWORD, role=User.Role.CURATOR, full_name='Второй')
        with patch('accounts.management.commands.recover_curator.getpass', side_effect=['NewRecoverySecret-781!', 'NewRecoverySecret-781!']):
            call_command('recover_curator', stdout=StringIO())
        self.curator.refresh_from_db()
        bootstrap.refresh_from_db()
        self.assertTrue(self.curator.check_password('NewRecoverySecret-781!'))
        self.assertEqual(bootstrap.curator_id, self.curator.pk)
        self.assertEqual(bootstrap.closed_at, original_time)
        self.assertEqual(self.client.get(reverse('accounts:curator_register')).status_code, 404)


    def test_registration_rollback_keeps_bootstrap_available(self):
        with patch('archive.models.Bootstrap.save', side_effect=IntegrityError('injected rollback')):
            response = self.client.post(reverse('accounts:curator_register'), curator_data())
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.exists())
        self.assertIsNone(Bootstrap.objects.get(pk=1).closed_at)
        self.assertEqual(self.client.post(reverse('accounts:curator_register'), curator_data()).status_code, 302)

    def test_session_failure_after_registration_does_not_reopen_bootstrap(self):
        with patch('accounts.views.login', side_effect=RuntimeError('injected session failure')):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse('accounts:curator_register'), curator_data())
        bootstrap = Bootstrap.objects.get(pk=1)
        self.assertIsNotNone(bootstrap.closed_at)
        self.assertEqual(User.objects.filter(role='CURATOR').count(), 1)
        self.assertEqual(bootstrap.curator_id, User.objects.get().pk)
        self.assertEqual(Client().get(reverse('accounts:curator_register')).status_code, 404)
        self.assertEqual(Client().post(reverse('accounts:curator_register'), curator_data('later@example.test')).status_code, 404)


@override_settings(**TEST_SETTINGS)
class AccountConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        Bootstrap.objects.get_or_create(pk=1)

    def test_two_first_registrations_only_commit_one_curator(self):
        def register_curator(email):
            close_old_connections()
            try:
                return Client().post(reverse('accounts:curator_register'), curator_data(email)).status_code
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(register_curator, ['first@example.test', 'second@example.test']))
        self.assertEqual(sorted(responses), [302, 404])
        self.assertEqual(User.objects.filter(role=User.Role.CURATOR).count(), 1)
        bootstrap = Bootstrap.objects.get(pk=1)
        self.assertIsNotNone(bootstrap.closed_at)
        self.assertEqual(bootstrap.curator_id, User.objects.get().pk)
