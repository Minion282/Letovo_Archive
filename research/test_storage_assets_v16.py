import io
import os
import time
from pathlib import Path
from django.conf import settings
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from . import test_document as support
from .models import WorkAttachment
from .services import save_draft
from .test_files import document_bytes


class SupplementCleanupTests(TestCase):
    setUp = support.DocumentWorkflowTests.setUp

    def test_cleanup_retains_supplements_even_before_draft_references_are_saved(self):
        work = save_draft(self.student, None, {'division': self.division, 'title': 'Пример', 'body': support.text_document()})
        payload = document_bytes('pdf')
        response = self.client.post(reverse('research:upload_attachment', args=[work.pk]),
                                    {'file': SimpleUploadedFile('Пример.pdf', payload)})
        self.assertEqual(response.status_code, 201, response.content)
        asset = WorkAttachment.objects.get(pk=response.json()['id'])
        stored = Path(asset.file.path)
        orphan = Path(settings.MEDIA_ROOT) / 'unreferenced-test-file.bin'
        orphan.write_bytes(b'not referenced')
        old = time.time() - 48 * 3600
        os.utime(stored, (old, old)); os.utime(orphan, (old, old))
        call_command('cleanup_orphan_files', delete=True, minimum_age_hours=24, stdout=io.StringIO())
        self.assertTrue(stored.is_file())
        self.assertFalse(orphan.exists())
        self.assertEqual(stored.read_bytes(), payload)
