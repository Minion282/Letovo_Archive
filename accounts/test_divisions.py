"""HTTP authorization and enrollment regressions for organization divisions."""
from concurrent.futures import ThreadPoolExecutor

from django.db import IntegrityError, close_old_connections, transaction
from django.test import Client, RequestFactory, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from archive.models import ArchiveSettings, Bootstrap, Division, Section
from research.models import Work, WorkDraft
from .models import AssignmentEvent, Membership, User
from .scope import accessible_divisions, approved_moderator_for, assigned_moderator_for, get_active_division

PASSWORD = 'DivisionTests-857!'


def make_division(name, code):
    division = Division(name=name, description=f'Вымышленное описание: {name}')
    division.set_registration_code(code)
    division.save()
    return division


def archive_config():
    return ArchiveSettings.objects.create(name='Вымышленная организация', description='Тестовый архив', organization='Вымышленная школа', about='Материалы для тестирования')


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class DivisionMembershipHTTPTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.curator = User.objects.create_user('curator@example.test', PASSWORD, full_name='Куратор Организации', role='CURATOR')
        bootstrap = Bootstrap.objects.get(pk=1)
        bootstrap.curator = cls.curator
        bootstrap.closed_at = timezone.now()
        bootstrap.save(update_fields=['curator', 'closed_at'])
        cls.config = archive_config()
        cls.first = make_division('Гуманитарные науки', 'Humanities-Code-851!')
        cls.second = make_division('Естественные науки', 'Science-Code-629!')
        cls.third = make_division('Математика', 'Mathematics-Code-934!')
        cls.moderator = User.objects.create_user('moderator@example.test', PASSWORD, full_name='Модератор двух разделов', role='MODERATOR', moderator_status='APPROVED')
        cls.first_mod = Membership.objects.create(user=cls.moderator, division=cls.first, moderator_status='APPROVED')
        cls.second_mod = Membership.objects.create(user=cls.moderator, division=cls.second)
        cls.other_moderator = User.objects.create_user('othermod@example.test', PASSWORD, full_name='Другой модератор', role='MODERATOR')
        Membership.objects.create(user=cls.other_moderator, division=cls.first, moderator_status='APPROVED')
        cls.student = User.objects.create_user('student@example.test', PASSWORD, full_name='Ученик двух разделов', school_class='10А')
        cls.first_student = Membership.objects.create(user=cls.student, division=cls.first, assigned_moderator=cls.moderator)
        cls.second_student = Membership.objects.create(user=cls.student, division=cls.second)
        cls.single = User.objects.create_user('single@example.test', PASSWORD, full_name='Участник одного раздела', school_class='Year 12')
        Membership.objects.create(user=cls.single, division=cls.first, assigned_moderator=cls.moderator)

    def setUp(self):
        self.client.force_login(self.student)
        self.curator_client = Client()
        self.curator_client.force_login(self.curator)

    def request_with_session(self, user, selected=None):
        request = RequestFactory().get('/')
        request.user = user
        request.session = {} if selected is None else {'active_division_id': selected}
        return request

    def registration_data(self, email='new@example.test', code='Science-Code-629!'):
        return {'full_name': 'Новый ученик', 'email': email, 'school_class': '11Б', 'password1': PASSWORD, 'password2': PASSWORD, 'archive_code': code}

    def test_registration_uses_code_division_and_ignores_forged_membership(self):
        visitor = Client()
        data = self.registration_data()
        data.update({'division_id': self.first.pk, 'assigned_moderator': self.moderator.pk, 'moderator_status': 'APPROVED', 'role': 'CURATOR'})
        self.assertEqual(visitor.post(reverse('accounts:register', args=['student']), data).status_code, 302)
        user = User.objects.get(email='new@example.test')
        membership = Membership.objects.get(user=user)
        self.assertEqual(user.role, 'STUDENT')
        self.assertEqual(membership.division_id, self.second.pk)
        self.assertIsNone(membership.assigned_moderator_id)
        self.assertEqual(visitor.session['active_division_id'], self.second.pk)
        candidate = Client()
        self.assertEqual(candidate.post(reverse('accounts:register', args=['moderator']), self.registration_data('candidate@example.test')).status_code, 302)
        self.assertEqual(Membership.objects.get(user__email='candidate@example.test').moderator_status, 'PENDING')

    def test_closed_deleted_wrong_and_rotated_codes_cannot_enroll(self):
        visitor = Client()
        for name, changes in [('wrong', {}), ('closed', {'registration_open': False}), ('archived', {'is_active': False}), ('deleted', {'is_deleted': True})]:
            if changes:
                for field, value in changes.items():
                    setattr(self.second, field, value)
                self.second.save(update_fields=list(changes))
            response = visitor.post(reverse('accounts:register', args=['student']), self.registration_data(email=f'{name}@example.test', code='wrong' if name == 'wrong' else 'Science-Code-629!'))
            self.assertContains(response, 'Код раздела недействителен')
            self.assertFalse(User.objects.filter(email=f'{name}@example.test').exists())
            self.second.registration_open = True
            self.second.is_active = True
            self.second.is_deleted = False
            self.second.save(update_fields=['registration_open', 'is_active', 'is_deleted'])
        self.second.set_registration_code('FreshScience-Code-439!')
        self.second.save()
        self.assertContains(visitor.post(reverse('accounts:register', args=['student']), self.registration_data()), 'Код раздела недействителен')
        self.config.registration_open = False
        self.config.save()
        self.assertEqual(visitor.get(reverse('accounts:register_choice')).status_code, 404)
        self.assertContains(self.client.post(reverse('accounts:join_division'), {'archive_code': 'Mathematics-Code-934!'}), 'Код раздела недействителен')

    def test_join_keeps_existing_assignment_and_new_division_is_unassigned(self):
        self.client.force_login(self.single)
        self.assertEqual(self.client.post(reverse('accounts:join_division'), {'archive_code': 'Science-Code-629!'}).status_code, 302)
        first = Membership.objects.get(user=self.single, division=self.first)
        second = Membership.objects.get(user=self.single, division=self.second)
        self.assertEqual(first.assigned_moderator_id, self.moderator.pk)
        self.assertIsNone(second.assigned_moderator_id)
        self.assertEqual(self.client.session['active_division_id'], self.second.pk)
        self.assertContains(self.client.post(reverse('accounts:join_division'), {'archive_code': 'Science-Code-629!'}), 'Вы уже состоите')
        self.assertEqual(Membership.objects.filter(user=self.single).count(), 2)
        self.assertEqual(User.objects.filter(email=self.single.email).count(), 1)

    def test_login_requires_choice_for_multiple_divisions_and_choice_is_revalidated(self):
        visitor = Client()
        response = visitor.post(reverse('accounts:login'), {'username': self.student.email, 'password': PASSWORD})
        self.assertRedirects(response, reverse('accounts:choose_division'), fetch_redirect_response=False)
        self.assertNotIn('active_division_id', visitor.session)
        self.assertEqual(visitor.post(reverse('accounts:choose_division'), {'division': self.first.pk}).status_code, 302)
        self.assertEqual(visitor.session['active_division_id'], self.first.pk)
        self.assertEqual(visitor.post(reverse('accounts:choose_division'), {'division': self.third.pk}).status_code, 200)
        self.assertEqual(visitor.session['active_division_id'], self.first.pk)
        request = self.request_with_session(self.student, self.third.pk)
        self.assertIsNone(get_active_division(request))
        self.assertNotIn('active_division_id', request.session)
        self.first.is_active = False
        self.first.save(update_fields=['is_active'])
        request = self.request_with_session(self.student, self.first.pk)
        self.assertEqual(get_active_division(request), self.second)
        self.assertEqual(request.session['active_division_id'], self.second.pk)
        self.assertEqual(set(accessible_divisions(self.student)), {self.second})
        self.assertEqual(set(accessible_divisions(self.curator)), {self.second, self.third})
        self.student.is_active = False
        self.student.save(update_fields=['is_active'])
        self.assertFalse(accessible_divisions(self.student).exists())

    def test_single_division_auto_selects_and_malformed_session_ids_are_safe(self):
        for invalid in [None, 'not-an-id', -1, '9' * 300, {'wrong': 'type'}]:
            request = self.request_with_session(self.single, invalid)
            self.assertEqual(get_active_division(request), self.first)
        visitor = Client()
        self.assertEqual(visitor.post(reverse('accounts:login'), {'username': self.single.email, 'password': PASSWORD}).status_code, 302)
        self.assertEqual(visitor.session['active_division_id'], self.first.pk)

    def test_per_division_approval_never_inherits_global_or_other_division_status(self):
        self.assertTrue(approved_moderator_for(self.moderator, self.first))
        self.assertFalse(approved_moderator_for(self.moderator, self.second))
        self.assertEqual(self.moderator.moderator_status, 'APPROVED')
        client = Client()
        client.force_login(self.moderator)
        session = client.session
        session['active_division_id'] = self.second.pk
        session.save()
        self.assertContains(client.get(reverse('accounts:dashboard')), 'ещё рассматривает')
        response = self.curator_client.post(reverse('accounts:application', args=[self.moderator.pk]), {'division_id': self.second.pk, 'decision': 'APPROVED', 'comment': 'Одобрение только второго раздела'})
        self.assertEqual(response.status_code, 302)
        self.second_mod.refresh_from_db()
        self.assertEqual(self.second_mod.moderator_status, 'APPROVED')
        self.assertEqual(self.second_mod.application_decided_by_id, self.curator.pk)
        self.assertEqual(Membership.objects.get(pk=self.first_mod.pk).application_comment, '')
        self.curator_client.post(reverse('accounts:application', args=[self.moderator.pk]), {'division_id': self.second.pk, 'decision': 'REJECTED'})
        self.second_mod.refresh_from_db()
        self.assertEqual(self.second_mod.moderator_status, 'APPROVED')
        self.assertEqual(self.curator_client.post(reverse('accounts:application', args=[self.moderator.pk]), {'division_id': self.third.pk, 'decision': 'APPROVED'}).status_code, 404)

    def assignable_draft(self, owner, division):
        section, _ = Section.objects.get_or_create(division=division, normalized_name='назначения', defaults={'name': 'Назначения', 'description': 'Категория для назначения'})
        work = Work.objects.create(owner=owner, division=division)
        WorkDraft.objects.create(work=work, title='Работа ученика', section=section)
        return work.pk

    def test_assignments_are_independent_and_cross_division_moderator_post_is_rejected(self):
        url = reverse('accounts:assignment', args=[self.student.pk])
        first_work = self.assignable_draft(self.student, self.first)
        second_work = self.assignable_draft(self.student, self.second)
        self.client.post(reverse('accounts:moderator_request', args=[self.second.pk]), {
            'title': 'Работа ученика', 'abstract': 'Аннотация для подбора модератора во втором разделе',
        })
        self.assertEqual(self.curator_client.post(url, {'division_id': self.second.pk, 'work': second_work, 'moderator': self.other_moderator.pk}).status_code, 302)
        self.second_student.refresh_from_db()
        self.assertIsNone(self.second_student.assigned_moderator_id)
        self.assertEqual(AssignmentEvent.objects.count(), 0)
        self.curator_client.post(reverse('accounts:application', args=[self.moderator.pk]), {'division_id': self.second.pk, 'decision': 'APPROVED'})
        self.assertEqual(self.curator_client.post(url, {'division_id': self.second.pk, 'work': second_work, 'moderator': self.moderator.pk}).status_code, 302)
        self.assertEqual(self.curator_client.post(url, {'division_id': self.first.pk, 'work': first_work, 'moderator': self.other_moderator.pk}).status_code, 302)
        self.first_student.refresh_from_db()
        self.second_student.refresh_from_db()
        self.assertEqual(self.first_student.assigned_moderator_id, self.other_moderator.pk)
        self.assertEqual(self.second_student.assigned_moderator_id, self.moderator.pk)
        self.assertEqual(assigned_moderator_for(self.student, self.first), self.other_moderator)
        self.assertEqual(set(AssignmentEvent.objects.values_list('division_id', flat=True)), {self.first.pk, self.second.pk})
        self.assertEqual(self.client.post(url, {'division_id': self.first.pk, 'work': first_work, 'moderator': self.moderator.pk}).status_code, 403)
        self.assertEqual(self.curator_client.post(url, {'division_id': self.third.pk, 'moderator': self.moderator.pk}).status_code, 404)

    def test_global_deactivation_checks_assignments_in_every_division(self):
        response = self.curator_client.post(reverse('accounts:toggle_active', args=[self.moderator.pk]), follow=True)
        self.assertContains(response, 'Сначала переназначьте учеников')
        self.moderator.refresh_from_db()
        self.assertTrue(self.moderator.is_active)
        for membership in Membership.objects.filter(assigned_moderator=self.moderator):
            self.curator_client.post(reverse('accounts:assignment', args=[membership.user_id]), {'division_id': membership.division_id, 'work': self.assignable_draft(membership.user, membership.division), 'moderator': self.other_moderator.pk})
        self.student.assigned_moderator = self.moderator
        self.student.save(update_fields=['assigned_moderator'])
        self.curator_client.post(reverse('accounts:toggle_active', args=[self.moderator.pk]))
        self.moderator.refresh_from_db()
        self.assertFalse(self.moderator.is_active)
        self.assertFalse(approved_moderator_for(self.moderator, self.first))

    def test_deleted_division_assignments_do_not_permanently_block_deactivation(self):
        self.first.is_deleted = True
        self.first.is_active = False
        self.first.save(update_fields=['is_deleted', 'is_active'])
        confirmation = self.curator_client.get(reverse('accounts:active_confirmation', args=[self.moderator.pk]))
        self.assertContains(confirmation, 'Подтверждаю деактивацию')
        self.assertEqual(self.curator_client.post(reverse('accounts:toggle_active', args=[self.moderator.pk]), {'expected_active': '1'}).status_code, 302)
        self.moderator.refresh_from_db()
        self.assertFalse(self.moderator.is_active)
        self.first_student.refresh_from_db()
        self.assertEqual(self.first_student.assigned_moderator_id, self.moderator.pk)

    def test_users_global_list_shows_memberships_and_filters_by_membership(self):
        response = self.curator_client.get(reverse('accounts:users'), {'view': 'pending'})
        self.assertEqual(response.context['pending_count'], 1)
        self.assertEqual(list(response.context['page_obj']), [self.moderator])
        self.assertContains(response, self.first.name)
        self.assertContains(response, self.second.name)
        detail = self.curator_client.get(reverse('accounts:user_detail', args=[self.student.pk]))
        self.assertContains(detail, self.first.name)
        self.assertContains(detail, self.second.name)
        self.assertContains(detail, 'Для переназначения нужна работа из открытой категории.')
        self.assertContains(detail, 'Ученик ещё не подал заявку.')

    def test_join_and_switch_require_auth_csrf_and_supported_method(self):
        for name in ['accounts:choose_division', 'accounts:join_division']:
            self.assertEqual(Client().get(reverse(name)).status_code, 302)
            self.assertEqual(self.client.delete(reverse(name)).status_code, 405)
            csrf = Client(enforce_csrf_checks=True)
            csrf.force_login(self.student)
            self.assertEqual(csrf.post(reverse(name), {'archive_code': 'Mathematics-Code-934!', 'division': self.first.pk}).status_code, 403)
        self.assertEqual(self.curator_client.get(reverse('accounts:join_division')).status_code, 404)
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                Membership.objects.create(user=self.student, division=self.first)


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class DivisionJoinConcurrencyTests(TransactionTestCase):
    def test_concurrent_join_creates_one_membership(self):
        Bootstrap.objects.get_or_create(pk=1)
        archive_config()
        division = make_division('Одновременное присоединение', 'Concurrent-Code-682!')
        user = User.objects.create_user('student@example.test', PASSWORD, full_name='Ученик', school_class='10А')
        clients = []
        for _ in range(2):
            client = Client()
            client.force_login(user)
            clients.append(client)

        def post(client):
            close_old_connections()
            try:
                return client.post(reverse('accounts:join_division'), {'archive_code': 'Concurrent-Code-682!'}).status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(post, clients))
        self.assertEqual(sorted(results), [200, 302])
        self.assertEqual(Membership.objects.filter(user=user, division=division).count(), 1)
