"""Self-service profile and focused user-management HTTP regressions."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from archive.models import Bootstrap, Division
from .models import Membership, User
from .services import update_profile

PASSWORD = 'ProfileTest-824!'


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ProfileHTTPTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.curator = User.objects.create_user('curator@example.test', PASSWORD, full_name='Вымышленный Куратор', role='CURATOR')
        bootstrap, _ = Bootstrap.objects.get_or_create(pk=1)
        bootstrap.curator = cls.curator
        bootstrap.closed_at = timezone.now()
        bootstrap.save(update_fields=['curator', 'closed_at'])
        cls.moderator = User.objects.create_user('moderator@example.test', PASSWORD, full_name='Одобренный Модератор', role='MODERATOR', moderator_status='APPROVED')
        cls.pending = User.objects.create_user('candidate@example.test', PASSWORD, full_name='Кандидат в модераторы', role='MODERATOR')
        cls.student = User.objects.create_user('student@example.test', PASSWORD, full_name='Первый Ученик', school_class='10А', assigned_moderator=cls.moderator)
        cls.other = User.objects.create_user('other@example.test', PASSWORD, full_name='Другой Ученик', school_class='Year 12')
        cls.inactive = User.objects.create_user('inactive@example.test', PASSWORD, full_name='Неактивный Ученик', school_class='11Б', is_active=False)
        cls.division = Division.objects.create(name='Раздел профилей', description='Тестовый раздел для профилей')
        for person in [cls.moderator, cls.pending, cls.student, cls.other, cls.inactive]:
            Membership.objects.create(user=person, division=cls.division, moderator_status=person.moderator_status, assigned_moderator=person.assigned_moderator if person.role == 'STUDENT' else None)

    def setUp(self):
        self.client.force_login(self.student)

    def data(self, **changes):
        values = {'full_name': 'Обновлённое Имя', 'email': self.student.email, 'school_class': 'Year 13'}
        values.update(changes)
        return values

    def test_student_updates_only_own_fields_and_keeps_session(self):
        response = self.client.get(reverse('accounts:profile'))
        self.assertContains(response, 'Мой профиль')
        self.assertContains(response, 'Сменить пароль')
        self.assertContains(response, 'name="school_class"')
        second_session = Client()
        second_session.force_login(self.student)
        response = self.client.post(reverse('accounts:profile'), self.data(email=' NEW@EXAMPLE.TEST ', current_password=PASSWORD))
        self.assertRedirects(response, reverse('accounts:profile'))
        self.student.refresh_from_db()
        self.assertEqual(self.student.full_name, 'Обновлённое Имя')
        self.assertEqual(self.student.email, 'new@example.test')
        self.assertEqual(self.student.school_class, 'Year 13')
        self.assertEqual(self.client.get(reverse('accounts:profile')).status_code, 200)
        self.assertContains(second_session.get(reverse('accounts:profile')), 'new@example.test')

    def test_current_password_is_required_only_for_actual_email_change(self):
        self.assertEqual(self.client.post(reverse('accounts:profile'), self.data(email='STUDENT@EXAMPLE.TEST')).status_code, 302)
        for password in ['', 'wrong-password']:
            response = self.client.post(reverse('accounts:profile'), self.data(email='changed@example.test', current_password=password))
            self.assertContains(response, 'Для изменения почты введите верный текущий пароль.')
            self.assertNotContains(response, 'value="wrong-password"')
            self.student.refresh_from_db()
            self.assertEqual(self.student.email, 'student@example.test')
        self.assertEqual(self.client.post(reverse('accounts:profile'), self.data(full_name='Можно без пароля')).status_code, 302)
        self.student.refresh_from_db()
        self.assertEqual(self.student.full_name, 'Можно без пароля')

    def test_case_insensitive_taken_email_and_invalid_class_are_rejected(self):
        response = self.client.post(reverse('accounts:profile'), self.data(email='OTHER@EXAMPLE.TEST', current_password=PASSWORD))
        self.assertContains(response, 'Этот адрес уже используется. Укажите другой.')
        self.assertNotContains(response, self.other.full_name)
        self.student.refresh_from_db()
        self.assertEqual(self.student.email, 'student@example.test')
        self.assertEqual(self.client.post(reverse('accounts:profile'), self.data(school_class=' ')).status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual(self.student.school_class, '10А')

    def test_profile_payload_cannot_change_roles_assignments_status_or_other_users(self):
        original_other = (self.other.full_name, self.other.email)
        response = self.client.post(reverse('accounts:profile'), self.data(
            id=self.curator.pk, user_id=self.other.pk, role='CURATOR', assigned_moderator=self.pending.pk,
            moderator_status='APPROVED', is_active='0', is_superuser='1', is_staff='1',
        ))
        self.assertEqual(response.status_code, 302)
        self.student.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(self.student.role, 'STUDENT')
        self.assertEqual(self.student.assigned_moderator_id, self.moderator.pk)
        self.assertTrue(self.student.is_active)
        self.assertFalse(self.student.is_superuser)
        self.assertFalse(self.student.is_staff)
        self.assertEqual(self.student.moderator_status, 'PENDING')
        self.assertEqual((self.other.full_name, self.other.email), original_other)
        self.assertEqual(self.client.post(f'/accounts/profile/{self.other.pk}/', self.data()).status_code, 404)
        self.assertEqual(User.objects.filter(role='CURATOR').count(), 1)

    def test_each_role_can_edit_own_name_but_only_students_edit_class(self):
        bootstrap = Bootstrap.objects.get(pk=1)
        initial_closure = bootstrap.closed_at
        for person in [self.curator, self.moderator, self.pending]:
            self.client.force_login(person)
            self.assertNotContains(self.client.get(reverse('accounts:profile')), 'name="school_class"')
            self.assertEqual(self.client.post(reverse('accounts:profile'), {
                'full_name': 'Новое имя для роли', 'email': person.email, 'school_class': 'Подменённый класс',
                'role': 'STUDENT', 'is_active': '0',
            }).status_code, 302)
            person.refresh_from_db()
            self.assertEqual(person.full_name, 'Новое имя для роли')
            self.assertEqual(person.school_class, '')
            self.assertTrue(person.is_active)
        bootstrap.refresh_from_db()
        self.assertEqual(bootstrap.curator_id, self.curator.pk)
        self.assertEqual(bootstrap.closed_at, initial_closure)
        self.assertEqual(self.curator.role, 'CURATOR')
        self.assertEqual(self.pending.moderator_status, 'PENDING')

    def test_profile_requires_login_csrf_and_supported_method(self):
        self.assertEqual(Client().get(reverse('accounts:profile')).status_code, 302)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.student)
        self.assertEqual(csrf_client.post(reverse('accounts:profile'), self.data()).status_code, 403)
        self.assertEqual(self.client.delete(reverse('accounts:profile')).status_code, 405)
        self.client.force_login(self.inactive)
        self.assertEqual(self.client.get(reverse('accounts:profile')).status_code, 302)

    def test_service_uses_fresh_password_instead_of_stale_actor_hash(self):
        stale_actor = User.objects.get(pk=self.student.pk)
        fresh = User.objects.get(pk=self.student.pk)
        fresh.set_password('NewProfilePassword-926!')
        fresh.save(update_fields=['password'])
        with self.assertRaises(ValidationError):
            update_profile(stale_actor, full_name='Новое имя', email='new@example.test', school_class='10А', current_password=PASSWORD)
        self.student.refresh_from_db()
        self.assertEqual(self.student.email, 'student@example.test')
        update_profile(stale_actor, full_name='Новое имя', email='new@example.test', school_class='10А', current_password='NewProfilePassword-926!')
        self.student.refresh_from_db()
        self.assertEqual(self.student.email, 'new@example.test')

    def test_users_filter_has_one_group_and_preserves_search_and_legacy_links(self):
        self.client.force_login(self.curator)
        response = self.client.get(reverse('accounts:users'), {'view': 'pending'})
        self.assertEqual(response.context['pending_count'], 1)
        self.assertEqual(list(response.context['page_obj']), [self.pending])
        self.assertContains(response, 'Открыть пользователя')
        self.assertNotContains(response, '<select')
        self.assertContains(response, 'aria-current="page"')
        response = self.client.get(reverse('accounts:users'), {'view': 'students', 'q': 'Year 12', 'role': 'MODERATOR'})
        self.assertEqual(list(response.context['page_obj']), [self.other])
        response = self.client.get(reverse('accounts:users'), {'role': 'MODERATOR', 'status': 'pending'})
        self.assertEqual(list(response.context['page_obj']), [self.pending])
        Membership.objects.filter(user=self.other).update(
            moderator_request_title='Работа ученика', moderator_request_abstract='Описание заявки',
        )
        response = self.client.get(reverse('accounts:users'), {'view': 'unassigned'})
        self.assertEqual(list(response.context['page_obj']), [self.other])

    def test_user_access_confirmation_is_read_only_and_separate_from_post(self):
        self.client.force_login(self.curator)
        confirmation_url = reverse('accounts:active_confirmation', args=[self.other.pk])
        response = self.client.get(confirmation_url)
        self.assertContains(response, 'Подтверждаю деактивацию')
        self.other.refresh_from_db()
        self.assertTrue(self.other.is_active)
        self.assertEqual(self.client.get(reverse('accounts:toggle_active', args=[self.other.pk])).status_code, 405)
        self.assertEqual(self.client.post(reverse('accounts:toggle_active', args=[self.other.pk]), {'expected_active': '1'}).status_code, 302)
        self.other.refresh_from_db()
        self.assertFalse(self.other.is_active)
        self.assertEqual(self.client.post(reverse('accounts:toggle_active', args=[self.other.pk]), {'expected_active': '1'}).status_code, 302)
        self.other.refresh_from_db()
        self.assertFalse(self.other.is_active)
        self.assertEqual(self.client.get(reverse('accounts:active_confirmation', args=[self.curator.pk])).status_code, 404)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(confirmation_url).status_code, 403)


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ProfileConcurrencyTests(TransactionTestCase):
    def test_two_accounts_cannot_take_same_email_and_loser_gets_friendly_error(self):
        users = [User.objects.create_user(f'person{number}@example.test', PASSWORD, full_name=f'Ученик {number}', school_class='10А') for number in range(2)]
        clients = []
        for user in users:
            client = Client()
            client.force_login(user)
            clients.append(client)
        barrier = Barrier(2)
        real_save = User.save

        def coordinated_save(user, *args, **kwargs):
            if 'email' in (kwargs.get('update_fields') or []):
                barrier.wait(timeout=10)
            return real_save(user, *args, **kwargs)

        def save_profile(client):
            close_old_connections()
            try:
                response = client.post(reverse('accounts:profile'), {'full_name': 'Ученик', 'email': 'shared@example.test', 'school_class': '11А', 'current_password': PASSWORD})
                return response.status_code, response.content.decode()
            finally:
                close_old_connections()

        with patch.object(User, 'save', coordinated_save), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save_profile, clients))
        self.assertEqual(sorted(status for status, _ in results), [200, 302])
        self.assertEqual(User.objects.filter(email='shared@example.test').count(), 1)
        failure_body = next(body for status, body in results if status == 200)
        self.assertIn('Этот адрес уже используется. Укажите другой.', failure_body)
