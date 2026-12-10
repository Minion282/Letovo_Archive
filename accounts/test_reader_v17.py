"""Reader signup, account isolation and deliberate enrollment as a participant."""
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from archive.models import ArchiveSettings, Bootstrap, Division, Section, Topic
from research.models import Work, WorkDraft, WorkLike, WorkVersion
from .models import Membership, User
from .scope import accessible_divisions, membership_for
from .services import connect_archive, join_division

PASSWORD = 'ReaderV17-729!Strong'
CODE = 'Reader-enrollment-721!'


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ReaderAccountTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.curator = User.objects.create_user('curator-reader@example.test', PASSWORD, full_name='Куратор', role=User.Role.CURATOR)
        Bootstrap.objects.filter(pk=1).update(curator=cls.curator, closed_at=timezone.now())
        cls.config = ArchiveSettings.objects.create(name='Архив читателей', description='Описание архива')
        cls.division = Division(name='Раздел читателей', description='Описание раздела')
        cls.division.set_registration_code(CODE)
        cls.division.save()
        cls.category = Section.objects.create(division=cls.division, name='Категория', description='Описание категории')
        cls.topic = Topic.objects.create(section=cls.category, name='Тема', description='Описание темы')
        cls.student = User.objects.create_user('student-reader@example.test', PASSWORD, full_name='Ученик', school_class='10А')
        Membership.objects.create(user=cls.student, division=cls.division)
        cls.work = Work.objects.create(owner=cls.student, division=cls.division)
        cls.version = WorkVersion.objects.create(work=cls.work, number=1, title='Публичная работа', section=cls.category, topic=cls.topic, abstract='Аннотация', public_author='Автор', body={'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Текст исследования.'}]}]})
        Work.objects.filter(pk=cls.work.pk).update(status=Work.Status.PUBLISHED, current_version=cls.version, published_version=cls.version, published_at=timezone.now())
        cls.work.refresh_from_db()
        cls.draft_work = Work.objects.create(owner=cls.student, division=cls.division)
        WorkDraft.objects.create(work=cls.draft_work, title='Закрытый черновик', section=cls.category, topic=cls.topic)
        cls.reader = User.objects.create_user('reader@example.test', PASSWORD, full_name='Читатель', role=User.Role.READER)

    def signup_data(self, **extra):
        return {'full_name': 'Новый Читатель', 'email': 'NEW.READER@example.test', 'password1': PASSWORD, 'password2': PASSWORD, **extra}

    def enrollment_data(self, **extra):
        return {'archive_code': CODE, 'school_class': '11Б', 'planned_section': self.category.pk, 'planned_topic': self.topic.pk, **extra}

    def test_reader_signup_without_code_membership_or_approval_and_crafted_privileges(self):
        url = reverse('accounts:register', args=['reader'])
        page = self.client.get(url)
        for field in ('archive_code', 'school_class', 'planned_section', 'planned_topic', 'role'):
            self.assertNotContains(page, f'name="{field}"')
        response = self.client.post(url, self.signup_data(role='CURATOR', is_superuser='1', is_staff='1', assigned_moderator=self.curator.pk, moderator_status='APPROVED', archive_code=CODE))
        self.assertRedirects(response, reverse('archive:home'), fetch_redirect_response=False)
        user = User.objects.get(email='new.reader@example.test')
        self.assertEqual(user.role, User.Role.READER)
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertEqual(user.school_class, '')
        self.assertIsNone(user.assigned_moderator_id)
        self.assertEqual(user.moderator_status, User.ModeratorStatus.PENDING)
        self.assertFalse(Membership.objects.filter(user=user).exists())
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)
        self.assertEqual(User.objects.filter(role=User.Role.CURATOR).count(), 1)

    def test_signup_validation_closed_registration_and_no_open_redirect(self):
        url = reverse('accounts:register', args=['reader'])
        self.assertContains(self.client.post(url, self.signup_data(email='READER@EXAMPLE.TEST')), 'уже существует')
        self.assertEqual(self.client.post(url, self.signup_data(password2='mismatch')).status_code, 200)
        for target in ('https://evil.example/path', '//evil.example/path', 'javascript:alert(1)'):
            client = Client()
            email = f'unsafe{len(User.objects.all())}@example.test'
            response = client.post(url, self.signup_data(email=email, next=target))
            self.assertRedirects(response, reverse('archive:home'), fetch_redirect_response=False)
        public_url = reverse('research:public_detail', args=[self.work.pk])
        response = Client().post(url, self.signup_data(email='with-next@example.test', next=public_url))
        self.assertRedirects(response, public_url, fetch_redirect_response=False)
        self.config.registration_open = False
        self.config.save(update_fields=['registration_open'])
        self.assertEqual(Client().post(url, self.signup_data(email='closed@example.test')).status_code, 404)
        self.assertFalse(User.objects.filter(email='closed@example.test').exists())
        self.assertEqual(Client().post(reverse('accounts:register', args=['curator']), self.signup_data()).status_code, 404)

    def test_guest_login_preserves_public_target_and_reader_default_is_public_archive(self):
        public_url = reverse('research:public_detail', args=[self.work.pk])
        login_url = reverse('accounts:login')
        page = self.client.get(login_url, {'next': public_url})
        self.assertContains(page, reverse('accounts:register', args=['reader']))
        self.assertContains(page, 'next=')
        response = self.client.post(login_url, {'username': self.reader.email.upper(), 'password': PASSWORD, 'next': public_url})
        self.assertRedirects(response, public_url, fetch_redirect_response=False)
        self.client.logout()
        response = self.client.post(login_url, {'username': self.reader.email, 'password': PASSWORD})
        self.assertRedirects(response, reverse('archive:home'), fetch_redirect_response=False)
        for target in ('https://evil.example/', '//evil.example/'):
            self.client.logout()
            self.assertRedirects(self.client.post(login_url, {'username': self.reader.email, 'password': PASSWORD, 'next': target}), reverse('archive:home'), fetch_redirect_response=False)

    def test_reader_has_only_basic_profile_password_and_public_navigation(self):
        self.client.force_login(self.reader)
        page = self.client.get(reverse('accounts:profile'))
        self.assertContains(page, 'Аккаунт читателя')
        self.assertContains(page, reverse('accounts:connect_choice'))
        for name in ('accounts:dashboard', 'research:index', 'research:new', 'research:notifications', 'accounts:choose_division', 'accounts:join_division'):
            self.assertNotContains(page, f'href="{reverse(name)}"')
        self.assertNotContains(page, 'name="school_class"')
        self.assertNotContains(page, 'dashboard-return')
        for name in ('accounts:dashboard', 'research:index'):
            self.assertRedirects(self.client.get(reverse(name)), reverse('archive:home'), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse('archive:home')).status_code, 200)
        self.assertEqual(self.client.get(reverse('research:public_detail', args=[self.work.pk])).status_code, 200)
        for page in (self.client.get(reverse('archive:home')), self.client.get(reverse('accounts:profile'))):
            for name in ('accounts:dashboard', 'research:index', 'accounts:join_division', 'accounts:choose_division', 'research:notifications'):
                self.assertNotContains(page, f'href="{reverse(name)}"')
        response = self.client.post(reverse('accounts:profile'), {'full_name': 'Новое имя', 'email': self.reader.email, 'role': 'CURATOR', 'is_staff': '1', 'school_class': '10А'})
        self.assertEqual(response.status_code, 302)
        self.reader.refresh_from_db()
        self.assertEqual((self.reader.full_name, self.reader.role, self.reader.school_class, self.reader.is_staff), ('Новое имя', User.Role.READER, '', False))
        response = self.client.post(reverse('accounts:profile'), {'full_name': 'Новое имя', 'email': 'new-address@example.test'})
        self.assertContains(response, 'Для изменения почты введите верный текущий пароль.')
        self.assertEqual(self.client.post(reverse('accounts:profile'), {'full_name': 'Новое имя', 'email': 'new-address@example.test', 'current_password': PASSWORD}).status_code, 302)
        new_password = 'ReaderPassword-812!'
        response = self.client.post(reverse('accounts:password_change'), {'old_password': PASSWORD, 'new_password1': new_password, 'new_password2': new_password})
        self.assertRedirects(response, reverse('accounts:profile'), fetch_redirect_response=False)
        self.reader.refresh_from_db()
        self.assertTrue(self.reader.check_password(new_password))
        self.assertEqual(self.client.get(reverse('accounts:profile')).status_code, 200)

    def test_reader_cannot_access_publication_management_or_join_without_connect(self):
        self.client.force_login(self.reader)
        for name in ('accounts:choose_division', 'accounts:join_division', 'accounts:users', 'archive:settings', 'archive:classification', 'research:new', 'research:prepare_document'):
            method = self.client.post if name == 'research:prepare_document' else self.client.get
            self.assertIn(method(reverse(name)).status_code, (403, 404), name)
        self.assertIn(self.client.get(reverse('accounts:user_detail', args=[self.student.pk])).status_code, (403, 404))
        for name in ('research:detail', 'research:edit', 'research:decision', 'research:visibility', 'research:submit'):
            self.assertIn(self.client.get(reverse(name, args=[self.work.pk])).status_code, (403, 404), name)
        for name in ('research:autosave', 'research:upload_image', 'research:upload_attachment'):
            self.assertIn(self.client.post(reverse(name, args=[self.work.pk]), {}).status_code, (403, 404), name)
        with self.assertRaises(PermissionDenied):
            join_division(self.reader, CODE)
        Membership.objects.create(user=self.reader, division=self.division)
        self.assertFalse(accessible_divisions(self.reader).exists())
        self.assertIsNone(membership_for(self.reader, self.division))
        self.assertIn(self.client.get(reverse('research:detail', args=[self.draft_work.pk])).status_code, (403, 404))

    def test_connect_validates_current_code_and_publication_plan_in_target_division(self):
        foreign = Division(name='Другой раздел', description='Описание другого раздела')
        foreign.set_registration_code('OtherReader-348!')
        foreign.save()
        category = Section.objects.create(division=foreign, name='Другая категория', description='Другая категория')
        topic = Topic.objects.create(section=category, name='Другая тема', description='Другая тема')
        self.client.force_login(self.reader)
        url = reverse('accounts:connect', args=['student'])
        for data in (self.enrollment_data(planned_section=category.pk), self.enrollment_data(planned_topic=topic.pk), self.enrollment_data(planned_topic='')):
            self.assertEqual(self.client.post(url, data).status_code, 200)
            self.assertFalse(Membership.objects.filter(user=self.reader).exists())
        self.config.registration_open = False
        self.config.save(update_fields=['registration_open'])
        self.assertEqual(self.client.post(url, self.enrollment_data()).status_code, 404)
        self.reader.refresh_from_db()
        self.assertEqual(self.reader.role, User.Role.READER)

    def test_reader_connect_student_keeps_identity_and_likes_and_does_not_repeat(self):
        self.client.force_login(self.reader)
        like = WorkLike.objects.create(work=self.work, user=self.reader)
        user_id, password_hash = self.reader.pk, self.reader.password
        url = reverse('accounts:connect', args=['student'])
        self.assertContains(self.client.get(reverse('accounts:connect_choice')), 'Ваш аккаунт и лайки сохранятся')
        invalid = self.client.post(url, self.enrollment_data(archive_code='invalid'))
        self.assertContains(invalid, 'Код раздела недействителен')
        self.reader.refresh_from_db()
        self.assertEqual(self.reader.role, User.Role.READER)
        self.assertFalse(Membership.objects.filter(user=self.reader).exists())
        response = self.client.post(url, self.enrollment_data(role='CURATOR', is_superuser='1', is_active='0'))
        self.assertRedirects(response, reverse('accounts:dashboard'), fetch_redirect_response=False)
        self.reader.refresh_from_db()
        self.assertEqual((self.reader.pk, self.reader.password, self.reader.role, self.reader.school_class), (user_id, password_hash, User.Role.STUDENT, '11Б'))
        self.assertFalse(self.reader.is_superuser)
        self.assertTrue(self.reader.is_active)
        membership = Membership.objects.get(user=self.reader)
        self.assertEqual((membership.division_id, membership.planned_section_id, membership.planned_topic_id), (self.division.pk, self.category.pk, self.topic.pk))
        self.assertIsNone(membership.assigned_moderator_id)
        self.assertTrue(WorkLike.objects.filter(pk=like.pk, user_id=user_id).exists())
        self.assertEqual(self.client.post(url, self.enrollment_data()).status_code, 403)
        self.assertEqual(Membership.objects.filter(user=self.reader).count(), 1)
        self.assertEqual(self.client.get(reverse('research:new')).status_code, 200)

    def test_connect_moderator_is_pending_and_cannot_select_curator_or_bypass_plan(self):
        self.client.force_login(self.reader)
        for role in ('curator', 'READER', 'made-up'):
            self.assertEqual(self.client.post(reverse('accounts:connect', args=[role]), self.enrollment_data()).status_code, 404)
        self.assertContains(self.client.post(reverse('accounts:connect', args=['student']), self.enrollment_data(school_class='')), 'Обязательное поле')
        response = self.client.post(reverse('accounts:connect', args=['moderator']), {'archive_code': CODE, 'role': 'CURATOR', 'moderator_status': 'APPROVED'})
        self.assertRedirects(response, reverse('accounts:dashboard'), fetch_redirect_response=False)
        self.reader.refresh_from_db()
        self.assertEqual(self.reader.role, User.Role.MODERATOR)
        self.assertEqual(Membership.objects.get(user=self.reader).moderator_status, User.ModeratorStatus.PENDING)
        self.assertContains(self.client.get(reverse('accounts:dashboard')), 'ещё рассматривает')
        self.assertFalse(self.reader.is_approved_moderator)
        self.assertEqual(self.client.get(reverse('accounts:connect_choice')).status_code, 403)
        with self.assertRaises(PermissionDenied):
            connect_archive(self.reader, User.Role.STUDENT, CODE, school_class='10А')
        with self.assertRaises(PermissionDenied):
            connect_archive(self.student, User.Role.CURATOR, CODE)

    def test_csrf_no_store_registration_throttle_and_inactive_reader(self):
        csrf_client = Client(enforce_csrf_checks=True)
        signup_url = reverse('accounts:register', args=['reader'])
        self.assertEqual(csrf_client.post(signup_url, self.signup_data()).status_code, 403)
        csrf_client.force_login(self.reader)
        self.assertEqual(csrf_client.post(reverse('accounts:connect', args=['student']), self.enrollment_data()).status_code, 403)
        for url in (signup_url, reverse('accounts:connect_choice'), reverse('accounts:profile')):
            self.assertIn('no-store', csrf_client.get(url)['Cache-Control'])
        with override_settings(AUTH_THROTTLE_ENABLED=True, AUTH_THROTTLE_IP_LIMIT=1, AUTH_THROTTLE_IDENTITY_LIMIT=1):
            client = Client(REMOTE_ADDR='203.0.113.47')
            self.assertEqual(client.post(signup_url, {}).status_code, 200)
            self.assertEqual(client.post(signup_url, {}).status_code, 429)
        self.reader.is_active = False
        self.reader.save(update_fields=['is_active'])
        response = Client().post(reverse('accounts:login'), {'username': self.reader.email, 'password': PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Client().get(reverse('accounts:profile')).status_code, 302)

    def test_database_role_constraint_and_curator_reader_management(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=self.reader.pk).update(role='UNKNOWN')
        self.client.force_login(self.curator)
        response = self.client.get(reverse('accounts:users'), {'view': 'readers'})
        self.assertEqual(list(response.context['page_obj']), [self.reader])
        detail = self.client.get(reverse('accounts:user_detail', args=[self.reader.pk]))
        self.assertContains(detail, 'Участие в разделах и назначение модератора не требуются')
        self.assertNotContains(detail, 'Он может ввести код в своём кабинете')


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ReaderConnectConcurrencyTests(TransactionTestCase):
    def test_concurrent_student_and_moderator_enrollment_commit_only_one_role(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import close_old_connections
        Bootstrap.objects.get_or_create(pk=1)
        ArchiveSettings.objects.create(name='Архив параллельных заявок', description='Описание')
        division = Division(name='Раздел параллельных заявок', description='Описание', uses_topics=False)
        division.set_registration_code('ConcurrentReader-823!')
        division.save()
        reader = User.objects.create_user('concurrent-reader@example.test', PASSWORD, full_name='Читатель', role=User.Role.READER)
        start = Barrier(2)

        def enroll(role):
            close_old_connections()
            try:
                stale_actor = User.objects.get(pk=reader.pk)
                start.wait(timeout=10)
                try:
                    result, membership = connect_archive(stale_actor, role, 'ConcurrentReader-823!', school_class='11А')
                except PermissionDenied:
                    return 'denied'
                return result.role
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(enroll, [User.Role.STUDENT, User.Role.MODERATOR]))
        self.assertEqual(results.count('denied'), 1)
        reader.refresh_from_db()
        self.assertEqual(reader.role, next(result for result in results if result != 'denied'))
        self.assertEqual(Membership.objects.filter(user=reader, division=division).count(), 1)
        self.assertEqual(Membership.objects.get(user=reader).moderator_status, User.ModeratorStatus.PENDING)
