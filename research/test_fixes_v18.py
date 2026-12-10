from types import SimpleNamespace
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from archive.models import ArchiveSettings, Division
from accounts.models import User
from research.assets import validate_publication_cover
from research.review_fields import clean_metadata_comments

class RevisionTests(TestCase):
    def setUp(self):
        self.config=ArchiveSettings.objects.create(name='Архив',description='Описание')
        self.curator=User.objects.create_user('curator18@example.test','Safe-password-123',full_name='Куратор',role='CURATOR')
        self.division=Division(name='Старый раздел',description='Описание');self.division.set_registration_code('LegacyCode123');self.division.save()
        Division.objects.filter(pk=self.division.pk).update(encrypted_registration_code='')
    def test_legacy_code_view_and_legacy_get_do_not_deny_curator(self):
        self.client.force_login(self.curator)
        self.assertEqual(self.client.get(reverse('archive:division_code',args=[self.division.pk])).status_code,200)
        self.assertEqual(self.client.get(reverse('archive:division_rotate_code',args=[self.division.pk])).status_code,302)
        self.assertEqual(self.client.post(reverse('archive:division_code',args=[self.division.pk]),{'current_code':'LegacyCode123'}).status_code,302)
        self.division.refresh_from_db();self.assertEqual(self.division.get_registration_code(),'LegacyCode123')
    def test_comment_legacy_empty_object_and_invalid_shape(self):
        self.assertEqual(clean_metadata_comments({}),[])
        with self.assertRaisesMessage(ValidationError,'прочитать'):clean_metadata_comments('bad')
        with self.assertRaisesMessage(ValidationError,'100'):clean_metadata_comments([{}]*101)
    @override_settings(REQUIRE_CARD_IMAGE=True)
    def test_cover_required_only_when_both_policies_enable_it(self):
        work=SimpleNamespace(division=self.division)
        with self.assertRaisesMessage(ValidationError,'Добавьте фотографию'):validate_publication_cover(SimpleNamespace(cover_image=None),work)
        with self.assertRaisesMessage(ValidationError,'1200'):validate_publication_cover(SimpleNamespace(cover_image=SimpleNamespace(width=640,height=400)),work)
        validate_publication_cover(SimpleNamespace(cover_image=SimpleNamespace(width=1200,height=675)),work)
        self.division.allow_card_images=False;validate_publication_cover(SimpleNamespace(cover_image=None),work)
    def test_code_not_public(self):
        self.assertEqual(self.client.get(reverse('archive:division_code',args=[self.division.pk])).status_code,302)
    def test_server_checks_uploaded_cover_dimensions(self):
        from tempfile import TemporaryDirectory
        from django.core.files.uploadedfile import SimpleUploadedFile
        from research.models import Work
        from research.test_document import image_bytes
        work=Work.objects.create(owner=self.curator,division=self.division)
        self.client.force_login(self.curator)
        with TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            url=reverse('research:upload_cover',args=[work.pk])
            bad=self.client.post(url,{'image':SimpleUploadedFile('wrong.png',image_bytes())})
            self.assertEqual(bad.status_code,400);self.assertIn('1200',bad.json()['error'])
            good=self.client.post(url,{'image':SimpleUploadedFile('valid.png',image_bytes(size=(1200,675)))})
            self.assertEqual(good.status_code,201)
