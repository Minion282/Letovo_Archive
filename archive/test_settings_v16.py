"""Canonical branding, invitation-code privacy and division-wide topic mode."""
from django.contrib.auth.hashers import make_password
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from .forms import ArchiveSettingsForm
from .models import ArchiveSettings, Bootstrap, Division, Section, Topic


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ArchiveSettingsV16Tests(TestCase):
    def setUp(self):
        self.curator = User.objects.create_user('curator-v16@example.test', 'Test-Password-543!', full_name='Куратор архива', role='CURATOR')
        Bootstrap.objects.filter(pk=1).update(curator=self.curator, closed_at=timezone.now())
        self.config = ArchiveSettings.objects.create(name='Название архива', description='Единое описание архива', organization='Старое имя', about='Старое описание')
        self.division = Division.objects.create(name='Раздел', description='Описание раздела')
        self.student = User.objects.create_user('student-v16@example.test', 'Test-Password-543!', full_name='Ученик', role='STUDENT')
        self.client.force_login(self.curator)

    def test_settings_has_two_text_fields_and_saves_canonical_branding(self):
        form = ArchiveSettingsForm({'name':'Новое название', 'description':'Единое полное описание', 'theme':'blue', 'registration_open':'on', 'allow_card_images':'on'}, instance=self.config)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertNotIn('organization', form.fields)
        self.assertNotIn('about', form.fields)
        saved = form.save()
        self.assertEqual(saved.organization, saved.name)
        self.assertEqual(saved.about, saved.description)
        self.assertTrue(saved.allow_card_images)
        self.assertFalse(ArchiveSettingsForm({'name':' ', 'description':' ', 'theme':'blue'}, instance=saved).is_valid())

    def test_home_has_all_description_and_no_about_link(self):
        self.client.logout()
        response = self.client.get(reverse('archive:home'))
        self.assertContains(response, self.config.name)
        self.assertContains(response, self.config.description)
        self.assertNotContains(response, 'Старое имя')
        self.assertNotContains(response, 'href="/about/"')
        self.assertRedirects(self.client.get(reverse('archive:about')), reverse('archive:home'), status_code=301)

    def test_view_code_is_curator_only_private_and_never_rotates(self):
        secret = 'Curator-Code-9237'
        self.division.set_registration_code(secret)
        self.division.save()
        stored_hash = self.division.registration_code_hash
        self.assertNotIn(secret, self.division.encrypted_registration_code)
        url = reverse('archive:division_code', args=[self.division.pk])
        for _ in range(2):
            response = self.client.get(url)
            self.assertContains(response, secret)
            self.assertIn('no-store', response['Cache-Control'])
        self.division.refresh_from_db()
        self.assertEqual(stored_hash, self.division.registration_code_hash)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertNotContains(self.client.get(reverse('archive:home')), secret)

    def test_legacy_code_can_be_remembered_without_rotation_and_wrong_code_does_nothing(self):
        secret = 'Legacy-Recorded-Code-4372'
        hashed = make_password(secret)
        Division.objects.filter(pk=self.division.pk).update(registration_code_hash=hashed, encrypted_registration_code='')
        url = reverse('archive:division_code', args=[self.division.pk])
        response = self.client.get(url)
        self.assertContains(response, 'Прежний код пока недоступен')
        self.division.refresh_from_db()
        self.assertEqual(self.division.encrypted_registration_code, '')
        self.assertContains(self.client.post(url, {'current_code':'Wrong-Code-111'}), 'Код не совпадает')
        self.assertRedirects(self.client.post(url, {'current_code':secret}), url)
        self.division.refresh_from_db()
        self.assertEqual(self.division.registration_code_hash, hashed)
        self.assertEqual(self.division.get_registration_code(), secret)

    def test_valid_legacy_join_check_remembers_code_but_tamper_and_new_secret_do_not_reveal_it(self):
        secret = 'Legacy-Join-Code-734'
        self.division.registration_code_hash = make_password(secret)
        self.division.save(update_fields=['registration_code_hash'])
        original_hash = self.division.registration_code_hash
        self.assertTrue(self.division.check_registration_code(secret))
        self.division.refresh_from_db()
        self.assertTrue(self.division.encrypted_registration_code)
        with override_settings(SECRET_KEY='completely-different-secret-for-rotation'):
            self.assertIsNone(self.division.get_registration_code())
        self.assertEqual(self.division.registration_code_hash, original_hash)
        self.division.encrypted_registration_code = 'tampered-ciphertext'
        self.assertIsNone(self.division.get_registration_code())

    def test_remember_code_post_requires_csrf(self):
        self.division.set_registration_code('Code-For-CSRF-8534')
        self.division.save()
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.curator)
        self.assertEqual(client.post(reverse('archive:division_code', args=[self.division.pk]), {'current_code':'Code-For-CSRF-8534'}).status_code, 403)

    def test_category_creation_can_switch_whole_division_to_no_topics_without_deleting_history(self):
        existing = Section.objects.create(division=self.division, name='Прежняя категория', description='Описание прежней категории')
        old_topic = Topic.objects.create(section=existing, name='Сохранённая тема', description='Описание темы')
        response = self.client.post(reverse('archive:section_create'), {'division':self.division.pk, 'name':'Категория без тем', 'description':'Работы прямо в категории', 'uses_topics':'no', 'is_active':'on'})
        self.assertEqual(response.status_code, 302)
        self.division.refresh_from_db()
        self.assertFalse(self.division.uses_topics)
        self.assertTrue(Topic.objects.filter(pk=old_topic.pk, is_deleted=False).exists())
        self.assertEqual(self.client.get(reverse('archive:bulk_topics', args=[existing.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('archive:topic_edit', args=[old_topic.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('archive:catalog_topics'), {'section':existing.pk}).json()['topics'], [])
        page = self.client.get(reverse('archive:division_detail', args=[self.division.pk]))
        self.assertNotContains(page, old_topic.name)

    def test_mode_without_topics_rejects_posted_topic_list_atomically(self):
        response = self.client.post(reverse('archive:section_create'), {'division':self.division.pk, 'name':'Не сохранять', 'description':'Описание', 'uses_topics':'no', 'topics':'Тема | Описание', 'is_active':'on'})
        self.assertContains(response, 'оставьте список тем пустым')
        self.assertFalse(Section.objects.filter(name='Не сохранять').exists())
        self.division.refresh_from_db()
        self.assertTrue(self.division.uses_topics)

    def test_theme_favicon_uses_closed_palette_and_does_not_cache_old_green(self):
        self.client.logout()
        for theme, color in [('blue','#285eaa'),('burgundy','#8b3d57'),('forest','#146b4f')]:
            ArchiveSettings.objects.filter(pk=1).update(theme=theme)
            response = self.client.get(reverse('archive:favicon'))
            self.assertEqual(response['Content-Type'],'image/svg+xml')
            self.assertEqual(response['X-Content-Type-Options'],'nosniff')
            self.assertIn('no-store',response['Cache-Control'])
            self.assertContains(response,color)
            self.assertNotContains(response,self.config.name)
        ArchiveSettings.objects.filter(pk=1).update(theme='bad-color<script>')
        response=self.client.get(reverse('archive:favicon'))
        self.assertNotContains(response,'<script>')
        self.assertContains(response,'#146b4f')
