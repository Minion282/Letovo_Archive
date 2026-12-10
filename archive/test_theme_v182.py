from django.test import TestCase
from django.urls import reverse
from archive.models import ArchiveSettings, Bootstrap
from django.utils import timezone
from archive.forms import ArchiveSettingsForm
from accounts.models import User

class LetovoThemeTests(TestCase):
    def setUp(self):
        self.config=ArchiveSettings.objects.create(name='Архив',description='Описание')
        self.curator=User.objects.create_user('ui@example.test','Test-password-123',full_name='Куратор',role='CURATOR')
        Bootstrap.objects.filter(pk=1).update(curator=self.curator,closed_at=timezone.now())
    def test_curator_can_save_letovo_and_it_is_used_for_guest_pages(self):
        self.client.force_login(self.curator)
        response=self.client.post(reverse('archive:organization_settings'),{'name':'Архив','description':'Описание','theme':'letovo','registration_open':'on','allow_card_images':'on'})
        self.assertEqual(response.status_code,302)
        self.config.refresh_from_db();self.assertEqual(self.config.theme,'letovo')
        self.client.logout()
        self.assertContains(self.client.get(reverse('archive:home')),'data-theme="letovo"')
        self.assertContains(self.client.get(reverse('archive:favicon')),'#143282')
    def test_invalid_theme_is_not_persisted(self):
        form=ArchiveSettingsForm({'name':'Архив','description':'Описание','theme':'untrusted'},instance=self.config)
        self.assertFalse(form.is_valid());self.assertIn('theme',form.errors)
        self.config.refresh_from_db();self.assertEqual(self.config.theme,'forest')
