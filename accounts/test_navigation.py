"""Division-count navigation rules for profile, chooser and work dashboard."""
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from archive.models import ArchiveSettings, Bootstrap, Division
from .models import Membership, User

PASSWORD = 'NavigationTests-681!'


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class DivisionNavigationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.curator = User.objects.create_user('curator-navigation@example.test', PASSWORD, full_name='Куратор Организации', role='CURATOR')
        bootstrap = Bootstrap.objects.get(pk=1)
        bootstrap.curator = cls.curator
        bootstrap.closed_at = timezone.now()
        bootstrap.save(update_fields=['curator', 'closed_at'])
        ArchiveSettings.objects.create(name='Архив навигации', description='Описание архива', organization='Вымышленная школа', about='Тестовые данные')
        cls.first = Division.objects.create(name='Первый раздел', description='Описание первого раздела')
        cls.second = Division.objects.create(name='Второй раздел', description='Описание второго раздела')
        cls.student = User.objects.create_user('student-navigation@example.test', PASSWORD, full_name='Ученик', school_class='10А')
        cls.moderator = User.objects.create_user('moderator-navigation@example.test', PASSWORD, full_name='Модератор', role='MODERATOR')
        cls.no_memberships = User.objects.create_user('new-navigation@example.test', PASSWORD, full_name='Ученик без разделов', school_class='11Б')
        Membership.objects.create(user=cls.student, division=cls.first)
        Membership.objects.create(user=cls.moderator, division=cls.first, moderator_status='APPROVED')

    def join_href(self):
        return f'href="{reverse("accounts:join_division")}"'

    def switch_href(self):
        return f'href="{reverse("accounts:choose_division")}"'

    def login(self, person):
        self.client.force_login(person)

    def dashboard(self):
        return self.client.get(reverse('accounts:dashboard'), follow=True)

    def test_one_division_join_is_only_in_profile_for_student_and_moderator(self):
        for person in [self.student, self.moderator]:
            self.login(person)
            profile = self.client.get(reverse('accounts:profile'))
            self.assertContains(profile, self.join_href(), count=1)
            self.assertNotContains(profile, self.switch_href())
            self.assertContains(profile, f'href="{reverse("accounts:dashboard")}"')
            chooser = self.client.get(reverse('accounts:choose_division'))
            self.assertNotContains(chooser, self.join_href())
            dashboard = self.dashboard()
            self.assertNotContains(dashboard, self.join_href())
            self.assertNotContains(dashboard, self.switch_href())
            self.assertContains(dashboard, f'href="{reverse("accounts:profile")}"')

    def test_two_division_join_moves_to_chooser_and_switch_remains_in_profile_dashboard(self):
        for person in [self.student, self.moderator]:
            Membership.objects.create(user=person, division=self.second, moderator_status='APPROVED')
            self.login(person)
            session = self.client.session
            session['active_division_id'] = self.first.pk
            session.save()
            profile = self.client.get(reverse('accounts:profile'))
            self.assertNotContains(profile, self.join_href())
            self.assertContains(profile, self.switch_href())
            chooser = self.client.get(reverse('accounts:choose_division'))
            self.assertContains(chooser, self.join_href(), count=1)
            dashboard = self.dashboard()
            self.assertNotContains(dashboard, self.join_href())
            self.assertContains(dashboard, self.switch_href(), count=1)

    def test_zero_divisions_join_is_available_through_profile_without_a_chooser_join_button(self):
        self.login(self.no_memberships)
        chooser = self.dashboard()
        self.assertContains(chooser, 'Доступных разделов пока нет')
        self.assertNotContains(chooser, self.join_href())
        self.assertContains(chooser, f'href="{reverse("accounts:profile")}"')
        self.assertContains(self.client.get(reverse('accounts:profile')), self.join_href(), count=1)

    def test_inaccessible_archived_division_does_not_move_join_from_profile(self):
        Membership.objects.create(user=self.student, division=self.second)
        self.second.is_active = False
        self.second.save(update_fields=['is_active'])
        self.login(self.student)
        self.assertContains(self.client.get(reverse('accounts:profile')), self.join_href(), count=1)
        self.assertNotContains(self.client.get(reverse('accounts:choose_division')), self.join_href())

    def test_pending_moderator_dashboard_has_profile_and_only_multi_division_switch(self):
        Membership.objects.filter(user=self.moderator, division=self.first).update(moderator_status='PENDING')
        self.login(self.moderator)
        response = self.dashboard()
        self.assertContains(response, 'Заявка модератора')
        self.assertContains(response, f'href="{reverse("accounts:profile")}"')
        self.assertNotContains(response, self.join_href())
        self.assertNotContains(response, self.switch_href())
        Membership.objects.create(user=self.moderator, division=self.second)
        response = self.dashboard()
        self.assertContains(response, self.switch_href(), count=1)
        self.assertNotContains(response, self.join_href())

    def test_login_and_root_start_multiple_division_users_at_chooser_without_a_selection_loop(self):
        for person in [self.student, self.moderator]:
            Membership.objects.create(user=person, division=self.second, moderator_status='APPROVED')
            client = Client()
            response = client.post(reverse('accounts:login'), {'username': person.email, 'password': PASSWORD})
            self.assertRedirects(response, reverse('accounts:choose_division'), fetch_redirect_response=False)
            chosen = client.post(reverse('accounts:choose_division'), {'division': self.first.pk}, follow=True)
            self.assertEqual(chosen.status_code, 200)
            self.assertEqual(chosen.request['PATH_INFO'], reverse('research:index'))
            self.assertEqual(client.session['active_division_id'], self.first.pk)
            response = client.get(reverse('archive:home'))
            self.assertRedirects(response, reverse('accounts:choose_division'), fetch_redirect_response=False)
            self.assertEqual(client.get(reverse('research:index')).status_code, 200)

    def test_curator_has_dashboard_body_controls_and_no_join_or_forced_login_choice(self):
        self.login(self.curator)
        dashboard = self.dashboard()
        for name in ['accounts:users', 'archive:settings', 'archive:classification', 'accounts:profile']:
            self.assertContains(dashboard, f'href="{reverse(name)}"')
        for name in ['accounts:profile', 'accounts:choose_division']:
            self.assertNotContains(self.client.get(reverse(name)), self.join_href())
        self.assertNotContains(dashboard, self.join_href())
        self.assertNotContains(dashboard, self.switch_href())
        self.assertNotContains(self.client.get(reverse('accounts:profile')), self.switch_href())
        self.assertContains(dashboard, f'href="{reverse("research:new")}"')
        visitor = Client()
        response = visitor.post(reverse('accounts:login'), {'username': self.curator.email, 'password': PASSWORD})
        self.assertRedirects(response, reverse('accounts:dashboard'), fetch_redirect_response=False)
        self.assertEqual(visitor.get(reverse('archive:home')).status_code, 200)
        public_home = Client().get(reverse('archive:home'))
        self.assertEqual(public_home.status_code, 200)
        self.assertNotContains(public_home, 'Об организации и архиве')
        self.assertContains(public_home, 'Все исследования')
        self.assertContains(public_home, 'Архив навигации')
        self.assertContains(public_home, 'Описание архива')
