"""Role-independent organization header and public division presentation."""
import io
import re
from html.parser import HTMLParser
from tempfile import TemporaryDirectory
from PIL import Image
from django.core.files.base import ContentFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from accounts.models import Membership, User
from .models import ArchiveSettings, Bootstrap, Division, Section, Topic


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.current = None
        self.forms = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'a':
            self.current = [attributes.get('href'), '']
        if tag == 'form':
            self.forms.append(attributes)

    def handle_data(self, value):
        if self.current is not None:
            self.current[1] += value

    def handle_endtag(self, tag):
        if tag == 'a' and self.current is not None:
            self.links.append((self.current[0], ' '.join(self.current[1].split())))
            self.current = None


class HeaderV13Tests(TestCase):
    def setUp(self):
        self.media = TemporaryDirectory()
        setting = override_settings(MEDIA_ROOT=self.media.name)
        setting.enable()
        self.addCleanup(setting.disable)
        self.addCleanup(self.media.cleanup)
        self.curator = User.objects.create_user('header-curator@example.test', 'Header-Example-2027!', role='CURATOR', full_name='Вымышленный куратор')
        Bootstrap.objects.filter(pk=1).update(curator=self.curator, closed_at=timezone.now())
        self.config = ArchiveSettings.objects.create(pk=1, name='Единое название архива', organization='Образовательная организация с длинным названием', description='Описание организации', about='Об архиве')
        self.divisions = [Division.objects.create(name=f'Направление {index}: междисциплинарные школьные исследования', description=f'Полное описание раздела {index}') for index in range(1, 6)]
        self.divisions[-1].is_active = False
        self.divisions[-1].save(update_fields=['is_active'])
        self.student = User.objects.create_user('header-student@example.test', 'Header-Example-2027!', role='STUDENT', full_name='Вымышленный ученик', school_class='10А')
        self.moderator = User.objects.create_user('header-moderator@example.test', 'Header-Example-2027!', role='MODERATOR', moderator_status='APPROVED', full_name='Вымышленный модератор')
        self.candidate = User.objects.create_user('header-candidate@example.test', 'Header-Example-2027!', role='MODERATOR', full_name='Вымышленный кандидат')
        for user in [self.student, self.moderator, self.candidate]:
            Membership.objects.create(user=user, division=self.divisions[0], moderator_status='APPROVED' if user is self.moderator else 'PENDING')
        self.category = Section.objects.create(division=self.divisions[0], name='История города', description='Описание категории: история города и сообщества')
        self.topic = Topic.objects.create(section=self.category, name='Городская память', description='Описание темы: методы изучения городской памяти')

    def response(self, user=None):
        client = Client()
        if user:
            client.force_login(user)
        return client.get(reverse('archive:division_detail', args=[self.divisions[0].pk]))

    def header(self, response):
        html = response.content.decode()
        return re.search(r'<header class="site-header">(.*?)</header>', html, re.S).group(1)

    def test_header_contains_only_brand_divisions_and_account_controls_for_every_role(self):
        for user in [None, self.curator, self.student, self.moderator, self.candidate]:
            with self.subTest(role=user.role if user else 'guest'):
                response = self.response(user)
                self.assertEqual(response.status_code, 200)
                header = self.header(response)
                parsed = Links(); parsed.feed(header)
                self.assertIn(self.config.name, header)
                self.assertNotIn(self.config.organization, header)
                self.assertNotIn('workspace-bar', header)
                self.assertNotIn('division-navigation', header)
                for label in ['Каталог', 'Об архиве', 'Личный кабинет', 'Уведомления', 'Сменить раздел', 'Присоединиться', 'Настройки']:
                    self.assertNotIn(label, header)
                expected = [(reverse('archive:home'), self.config.name)]
                divisions = [(reverse('archive:division_detail', args=[item.pk]), item.name) for item in self.divisions]
                account = [(reverse('accounts:profile'), 'Мой профиль')] if user else [(reverse('accounts:login'), 'Войти')]
                self.assertEqual(parsed.links, expected + divisions + account + divisions + account)
                if user:
                    self.assertEqual([form.get('method') for form in parsed.forms], ['post', 'post'])
                    self.assertTrue(all(form.get('action') == reverse('accounts:logout') for form in parsed.forms))
                    self.assertIn('csrfmiddlewaretoken', header)
                else:
                    self.assertFalse(parsed.forms)

    def test_logo_route_is_used_and_deleted_divisions_disappear_from_both_menus(self):
        image = io.BytesIO(); Image.new('RGB', (20, 20), 'green').save(image, 'PNG')
        self.config.logo.save('organization.png', ContentFile(image.getvalue()))
        self.divisions[1].is_deleted = True
        self.divisions[1].is_active = False
        self.divisions[1].save(update_fields=['is_deleted', 'is_active'])
        header = self.header(self.response())
        self.assertIn('src="' + reverse('archive:logo') + '"', header)
        self.assertNotIn(self.divisions[1].name, header)
        self.assertIn(self.divisions[-1].name, header)

    def test_public_division_shows_descriptions_and_only_research_action_for_all_roles(self):
        for user in [None, self.curator, self.student, self.moderator, self.candidate]:
            response = self.response(user)
            self.assertContains(response, self.divisions[0].description)
            self.assertContains(response, self.category.name)
            self.assertContains(response, self.category.description)
            self.assertContains(response, self.topic.name)
            self.assertContains(response, self.topic.description)
            self.assertContains(response, 'Публикации раздела')
            self.assertNotContains(response, 'Присоединиться к разделу')
            main = re.search(r'<main[^>]*>(.*?)</main>', response.content.decode(), re.S).group(1)
            actions = re.search(r'<div class="actions">(.*?)</div>', main, re.S).group(1)
            parsed = Links(); parsed.feed(actions)
            self.assertEqual(parsed.links, [(reverse('archive:catalog') + f'?division={self.divisions[0].pk}', 'Исследования раздела')])

    def test_home_asks_multi_division_participants_to_choose_even_with_session_scope(self):
        for user in [self.student, self.moderator]:
            client = Client(); client.force_login(user)
            self.assertEqual(client.get(reverse('archive:home')).status_code, 200)
            Membership.objects.create(user=user, division=self.divisions[1])
            session = client.session; session['active_division_id'] = self.divisions[0].pk; session.save()
            self.assertRedirects(client.get(reverse('archive:home')), reverse('accounts:choose_division'), fetch_redirect_response=False)
        curator = Client(); curator.force_login(self.curator)
        self.assertEqual(curator.get(reverse('archive:home')).status_code, 200)
        self.assertEqual(Client().get(reverse('archive:home')).status_code, 200)
