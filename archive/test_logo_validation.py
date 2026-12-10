import io
from types import SimpleNamespace
from unittest.mock import patch
import warnings

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from PIL import Image
from .image_validation import MAX_LOGO_BYTES, logo_upload_path, validate_logo


def image_bytes(format_name='PNG', size=(48, 32)):
    buffer = io.BytesIO()
    Image.new('RGB', size, '#336655').save(buffer, format=format_name)
    return buffer.getvalue()


class LogoValidationTests(SimpleTestCase):
    def test_valid_raster_formats_and_uppercase_unicode_names(self):
        for format_name, filename, mime in [('PNG', 'Логотип.PNG', 'image/png'), ('JPEG', 'Школа.JPEG', 'image/jpeg'), ('WEBP', 'Logo.webp', 'image/webp')]:
            with self.subTest(format=format_name):
                upload = SimpleUploadedFile(filename, image_bytes(format_name), content_type='application/octet-stream')
                upload.seek(3)
                metadata = validate_logo(upload)
                self.assertEqual(metadata['mime_type'], mime)
                self.assertEqual(metadata['original_name'], filename)
                self.assertEqual(upload.tell(), 0)
                self.assertEqual(upload.validated_logo, metadata)

    def test_unsupported_svg_gif_and_renamed_formats_are_rejected(self):
        cases = [
            ('logo.svg', b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'),
            ('logo.png', b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'),
            ('logo.gif', image_bytes('GIF')),
            ('logo.png', image_bytes('JPEG')),
            ('logo.jpeg', image_bytes('WEBP')),
        ]
        for filename, content in cases:
            with self.subTest(filename=filename):
                upload = SimpleUploadedFile(filename, content)
                with self.assertRaises(ValidationError):
                    validate_logo(upload)
                self.assertEqual(upload.tell(), 0)

    def test_empty_header_only_and_truncated_data_are_rejected(self):
        for filename, content in [('logo.png', b''), ('logo.png', b'\x89PNG\r\n\x1a\n'), ('logo.png', image_bytes('PNG')[:-20]), ('logo.jpg', image_bytes('JPEG')[:-20])]:
            upload = SimpleUploadedFile(filename, content)
            with self.assertRaises(ValidationError):
                validate_logo(upload)
            self.assertEqual(upload.tell(), 0)

    def test_declared_and_actual_file_size_are_bounded(self):
        upload = SimpleUploadedFile('logo.png', b'x' * (MAX_LOGO_BYTES + 1))
        with self.assertRaisesMessage(ValidationError, '2 МиБ'):
            validate_logo(upload)
        upload.size = 0
        with self.assertRaisesMessage(ValidationError, '2 МиБ'):
            validate_logo(upload)
        self.assertEqual(upload.tell(), 0)

    def test_extreme_dimensions_and_pixel_count_are_rejected(self):
        for size in [(4097, 1), (4001, 4001)]:
            upload = SimpleUploadedFile('logo.png', image_bytes('PNG', size))
            with self.assertRaisesMessage(ValidationError, '4096'):
                validate_logo(upload)
            self.assertEqual(upload.tell(), 0)

    def test_animated_raster_is_rejected(self):
        output = io.BytesIO()
        first = Image.new('RGB', (16, 16), 'red')
        second = Image.new('RGB', (16, 16), 'blue')
        first.save(output, format='PNG', save_all=True, append_images=[second], duration=100, loop=0)
        upload = SimpleUploadedFile('logo.png', output.getvalue())
        with self.assertRaisesMessage(ValidationError, 'без анимации'):
            validate_logo(upload)

    def test_decompression_bomb_warning_becomes_a_russian_validation_error(self):
        upload = SimpleUploadedFile('logo.png', image_bytes())
        def warn(*args, **kwargs):
            warnings.warn('image too large', Image.DecompressionBombWarning)
        with patch('archive.image_validation.Image.open', side_effect=warn):
            with self.assertRaisesMessage(ValidationError, 'Логотип повреждён'):
                validate_logo(upload)
        self.assertEqual(upload.tell(), 0)

    def test_storage_keys_are_random_and_cannot_include_user_paths(self):
        instance = SimpleNamespace(logo=None)
        first = logo_upload_path(instance, '../../Логотип.PNG')
        second = logo_upload_path(instance, '../../Логотип.PNG')
        self.assertRegex(first, r'^organization-logos/[0-9a-f]{32}\.png$')
        self.assertNotEqual(first, second)
        with self.assertRaises(ValidationError):
            logo_upload_path(instance, 'unsafe.svg')

    def test_storage_extension_uses_validated_upload_metadata(self):
        upload = SimpleUploadedFile('Школа.png', image_bytes())
        validate_logo(upload)
        instance = SimpleNamespace(logo=SimpleNamespace(_file=upload))
        self.assertTrue(logo_upload_path(instance, 'ignored.jpg').endswith('.png'))
