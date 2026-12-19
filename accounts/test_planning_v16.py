"""Enrollment plans and safe removal of rejected first-time applicants."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from archive.models import ArchiveSettings, Bootstrap, Division, Section, Topic
from research.models import Work
from .models import Membership, User
from .services import decide_application, join_division

PASSWORD = 'Plan-Archive-896!'


def fixture(case):
    case.curator = User.objects.create_user('curator@example.test', PASSWORD, full_name='Куратор', role='CURATOR')
    Bootstrap.objects.update_or_create(pk=1, defaults={'curator':case.curator, 'closed_at':timezone.now()})
    case.config = ArchiveSettings.objects.create(name='Архив', description='Описание', organization='Школа', about='Описание архива')
    case.first = Division(name='Первый раздел', description='Описание первого раздела')
    case.first.set_registration_code('First-Plan-913!'); case.first.save()
    case.second = Division(name='Второй раздел', description='Описание второго раздела')
    case.second.set_registration_code('Second-Plan-743!'); case.second.save()
    case.category = Section.objects.create(division=case.first, name='История', description='Исторические исследования')
    case.other_category = Section.objects.create(division=case.first, name='Общество', description='Общественные исследования')
    case.topic = Topic.objects.create(section=case.category, name='Источники', description='Изучение источников')
    case.other_topic = Topic.objects.create(section=case.other_category, name='Наблюдения', description='Изучение наблюдений')
    case.foreign_category = Section.objects.create(division=case.second, name='Природа', description='Изучение природы')
    case.foreign_topic = Topic.objects.create(section=case.foreign_category, name='Среда', description='Изучение среды')


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class EnrollmentWithoutPlanningTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        fixture(cls)

    def setUp(self):
        cache.clear()

    def data(self, **changes):
        result = {'full_name':'Новый ученик','email':'new@example.test','school_class':'10А','archive_code':'First-Plan-913!', 'password1':PASSWORD,'password2':PASSWORD,'planned_section':self.category.pk,'planned_topic':self.topic.pk}
        result.update(changes)
        return result

    def register(self, data):
        return self.client.post(reverse('accounts:register', args=['student']), data)

    def test_registration_uses_only_code_for_archive_selection(self):
        path = reverse('accounts:register', args=['student'])
        form = self.client.get(path).context['form']
        self.assertNotIn('planned_section', form.fields)
        self.assertNotIn('planned_topic', form.fields)
        self.assertEqual(self.register(self.data(planned_section=self.foreign_category.pk)).status_code, 302)
        member = Membership.objects.get(user__email='new@example.test')
        self.assertEqual(member.division_id, self.first.pk)
        self.assertIsNone(member.planned_section_id)
        self.assertIsNone(member.planned_topic_id)

    def test_registers_with_code_before_categories_or_topics_exist(self):
        self.foreign_topic.delete()
        self.foreign_category.delete()
        self.assertEqual(self.register(self.data(archive_code='Second-Plan-743!')).status_code, 302)

    def test_join_by_code_preserves_existing_membership(self):
        self.register(self.data())
        student = User.objects.get(email='new@example.test')
        first = Membership.objects.get(user=student)
        response = self.client.post(reverse('accounts:join_division'), {'archive_code': 'Second-Plan-743!'})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Membership.objects.filter(pk=first.pk).exists())
        self.assertIsNone(Membership.objects.get(user=student, division=self.second).planned_topic_id)
        with self.assertRaises(ValidationError):
            join_division(student, 'Second-Plan-743!')

    def test_retired_refresh_button_cannot_register_a_user(self):
        response = self.register(self.data(intent='refresh_plan'))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(User.objects.filter(email='new@example.test').exists())


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ModeratorRejectionTests(TestCase):
    @classmethod
    def setUpTestData(cls):fixture(cls)

    def candidate(self):
        user=User.objects.create_user('candidate@example.test',PASSWORD,full_name='Кандидат',role='MODERATOR')
        member=Membership.objects.create(user=user,division=self.first)
        return user,member

    def test_primary_rejection_removes_account_memberships_and_old_session(self):
        candidate,member=self.candidate();identifier=candidate.pk
        old=Client();old.force_login(candidate)
        curator=Client();curator.force_login(self.curator)
        response=curator.post(reverse('accounts:application',args=[identifier]),{'division_id':self.first.pk,'decision':'REJECTED'})
        self.assertRedirects(response,reverse('accounts:users'),fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(pk=identifier).exists());self.assertFalse(Membership.objects.filter(pk=member.pk).exists())
        self.assertEqual(old.get(reverse('accounts:dashboard')).status_code,302)

    def test_waiting_moderator_can_find_the_curator_contact(self):
        candidate, membership = self.candidate()
        client = Client(); client.force_login(candidate)
        response = client.get(reverse('accounts:dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.curator.full_name)
        self.assertContains(response, self.curator.email)

    def test_additional_division_rejection_keeps_existing_approved_account(self):
        candidate,member=self.candidate()
        Membership.objects.create(user=candidate,division=self.second,moderator_status='APPROVED')
        result=decide_application(self.curator,candidate.pk,'REJECTED','Приватная причина',division_id=self.first.pk)
        candidate.refresh_from_db();member.refresh_from_db()
        self.assertTrue(candidate.is_active);self.assertFalse(result.account_deleted)
        self.assertEqual(member.moderator_status,'REJECTED')
        self.assertEqual(Membership.objects.get(user=candidate,division=self.second).moderator_status,'APPROVED')
        visitor=Client();self.assertNotContains(visitor.get('/'),'Приватная причина')

    def test_protected_work_preserves_account_and_membership_but_disables_login(self):
        candidate,member=self.candidate()
        work=Work.objects.create(owner=candidate,division=self.first)
        result=decide_application(self.curator,candidate.pk,'REJECTED',division_id=self.first.pk)
        candidate.refresh_from_db();member.refresh_from_db()
        self.assertTrue(result.account_deactivated);self.assertFalse(candidate.is_active)
        self.assertEqual(member.moderator_status,'REJECTED');self.assertTrue(Work.objects.filter(pk=work.pk).exists())
        self.assertIn('Удаление невозможно',member.application_comment)

    def test_applicant_cannot_decide_and_repeated_decision_does_not_delete_approved(self):
        candidate,member=self.candidate();client=Client();client.force_login(candidate)
        self.assertEqual(client.post(reverse('accounts:application',args=[candidate.pk]),{'decision':'REJECTED'}).status_code,403)
        decide_application(self.curator,candidate.pk,'APPROVED',division_id=self.first.pk)
        with self.assertRaises(ValidationError):decide_application(self.curator,candidate.pk,'REJECTED',division_id=self.first.pk)
        self.assertTrue(User.objects.filter(pk=candidate.pk,is_active=True).exists())


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ApplicationDecisionRaceTests(TransactionTestCase):
    def setUp(self):fixture(self)

    def test_concurrent_approval_and_rejection_commit_only_one_decision(self):
        candidate=User.objects.create_user('race@example.test',PASSWORD,full_name='Кандидат',role='MODERATOR')
        member=Membership.objects.create(user=candidate,division=self.first)
        barrier=Barrier(2)
        def decide(action):
            close_old_connections()
            try:
                actor=User.objects.get(pk=self.curator.pk);barrier.wait(timeout=10)
                try:decide_application(actor,candidate.pk,action,division_id=self.first.pk);return 'committed'
                except (ValidationError,User.DoesNotExist):return 'blocked'
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:result=list(pool.map(decide,['APPROVED','REJECTED']))
        self.assertEqual(result.count('committed'),1,result)
        remaining=User.objects.filter(pk=candidate.pk).first()
        if remaining:self.assertEqual(Membership.objects.get(pk=member.pk).moderator_status,'APPROVED')
        else:self.assertFalse(Membership.objects.filter(pk=member.pk).exists())

    def test_deleted_applicant_returns_a_domain_error_for_a_stale_decision(self):
        candidate = User.objects.create_user('stale-candidate@example.test', PASSWORD, full_name='Кандидат', role='MODERATOR')
        Membership.objects.create(user=candidate, division=self.first)
        identifier = candidate.pk
        decide_application(self.curator, identifier, 'REJECTED', division_id=self.first.pk)
        with self.assertRaisesMessage(ValidationError, 'Заявка уже удалена'):
            decide_application(self.curator, identifier, 'APPROVED', division_id=self.first.pk)
