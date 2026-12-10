"""Document format and hostile-package regression tests, without persistent files."""
import io
import warnings
import zipfile
import zlib

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from pypdf import PdfWriter, get_configuration

from .validators import MIME_TYPES, safe_original_name, validate_document


def document_bytes(extension):
    """Generate real, fictional document bytes for HTTP tests and local demos."""
    output = io.BytesIO()
    if extension.casefold().lstrip('.') == 'pdf':
        writer = PdfWriter()
        writer.add_blank_page(width=300, height=400)
        writer.add_metadata({'/Title': 'Fictional school research'})
        writer.write(output)
    elif extension.casefold().lstrip('.') == 'docx':
        from docx import Document
        document = Document()
        document.add_heading('Вымышленное исследование', 0)
        document.add_paragraph('Тестовый материал для локального архива.')
        document.save(output)
    elif extension.casefold().lstrip('.') == 'pptx':
        from pptx import Presentation
        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[0])
        slide.shapes.title.text = 'Вымышленный проект'
        presentation.save(output)
    else:
        raise ValueError(extension)
    return output.getvalue()


def rewrite_package(data, replace=None, add=None):
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as original, zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as changed:
        for info in original.infolist():
            payload = original.read(info.filename)
            if replace:
                payload = replace(info.filename, payload)
            changed.writestr(info.filename, payload)
        for name, payload in (add or []):
            changed.writestr(name, payload)
    return output.getvalue()


@override_settings(MAX_UPLOAD_BYTES=25 * 1024 * 1024)
class DocumentValidationTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.documents = {extension: document_bytes(extension) for extension in ('pdf', 'docx', 'pptx')}

    def validate(self, name, content):
        upload = SimpleUploadedFile(name, content, content_type='application/octet-stream')
        result = validate_document(upload)
        self.assertEqual(upload.tell(), 0)
        return result

    def test_all_formats_and_uppercase_unicode_names(self):
        for extension, data in self.documents.items():
            with self.subTest(extension=extension):
                name = 'История_школы.' + extension.upper()
                result = self.validate(name, data)
                self.assertEqual(result['original_name'], name)
                self.assertEqual(result['mime_type'], MIME_TYPES['.' + extension])

    def test_empty_spoofed_pdf_and_unsupported_extensions(self):
        examples = [
            ('empty.pdf', b''),
            ('fake.pdf', b'%PDF-1.7\nnot a pdf\nstartxref\n0\n%%EOF\n'),
            ('renamed.pdf', self.documents['docx']),
            ('old.doc', self.documents['docx']),
            ('old.ppt', self.documents['pptx']),
        ]
        for name, data in examples:
            with self.subTest(name=name), self.assertRaises(ValidationError):
                self.validate(name, data)

    def test_declared_and_actual_size_are_enforced(self):
        with override_settings(MAX_UPLOAD_BYTES=20):
            with self.assertRaises(ValidationError):
                self.validate('big.pdf', self.documents['pdf'])
            upload = SimpleUploadedFile('hidden.pdf', self.documents['pdf'])
            upload.size = 1
            with self.assertRaises(ValidationError):
                validate_document(upload)
            self.assertEqual(upload.tell(), 0)

    def test_docx_and_pptx_are_not_interchangeable(self):
        for extension, source in [('docx', 'pptx'), ('pptx', 'docx')]:
            with self.subTest(extension=extension), self.assertRaises(ValidationError):
                self.validate('renamed.' + extension, self.documents[source])

    def test_ordinary_zip_rejected(self):
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w') as package:
            package.writestr('example.txt', 'Some text')
        with self.assertRaises(ValidationError):
            self.validate('ordinary.docx', output.getvalue())

    def test_unsafe_entries_rejected(self):
        for name in ('../outside.xml', '/absolute.xml', 'word/../x.xml', 'word\\x.xml', 'C:/x.xml', 'word//x.xml'):
            data = rewrite_package(self.documents['docx'], add=[(name, b'x')])
            with self.subTest(name=name), self.assertRaises(ValidationError):
                self.validate('unsafe.docx', data)

    def test_duplicates_case_conflicts_and_macros_rejected(self):
        for name in ('word/document.xml', 'WORD/DOCUMENT.XML', 'word/vbaProject.bin'):
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', UserWarning)
                data = rewrite_package(self.documents['docx'], add=[(name, b'x')])
            with self.subTest(name=name), self.assertRaises(ValidationError):
                self.validate('unsafe.docx', data)

    def test_xml_entities_are_rejected(self):
        payload = b'<!DOCTYPE Types [<!ENTITY x SYSTEM "file:///etc/passwd">]><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">&x;</Types>'
        data = rewrite_package(self.documents['docx'], replace=lambda name, value: payload if name == '[Content_Types].xml' else value)
        with self.assertRaises(ValidationError):
            self.validate('entity.docx', data)

    def test_wrong_main_xml_root_and_external_primary_relationship(self):
        for target in ('main-root', 'external'):
            def replace(name, value):
                if target == 'main-root' and name == 'word/document.xml':
                    return b'<unexpected/>'
                if target == 'external' and name == '_rels/.rels':
                    return value.replace(b'Target="word/document.xml"', b'Target="https://example.invalid/document.xml" TargetMode="External"')
                return value
            data = rewrite_package(self.documents['docx'], replace=replace)
            with self.subTest(target=target), self.assertRaises(ValidationError):
                self.validate('invalid.docx', data)

    def test_large_catalog_and_symlink_rejected(self):
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as package:
            for index in range(2050):
                package.writestr(f'data/{index}.txt', b'x')
        with self.assertRaises(ValidationError):
            self.validate('many.docx', output.getvalue())
        output = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(self.documents['docx'])) as original, zipfile.ZipFile(output, 'w') as changed:
            for info in original.infolist():
                changed.writestr(info.filename, original.read(info.filename))
            link = zipfile.ZipInfo('word/link.xml')
            link.external_attr = (0o120777 << 16)
            changed.writestr(link, '../secret')
        with self.assertRaises(ValidationError):
            self.validate('link.docx', output.getvalue())

    def test_compressed_xref_is_bounded_and_configuration_is_restored(self):
        def compressed_xref_pdf(oversized=False):
            payload = bytearray(b'%PDF-1.5\n')
            offsets = [0]
            objects = [
                b'<< /Type /Catalog /Pages 2 0 R >>',
                b'<< /Type /Pages /Count 1 /Kids [3 0 R] >>',
                b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] >>',
            ]
            for number, value in enumerate(objects, 1):
                offsets.append(len(payload))
                payload.extend(str(number).encode() + b' 0 obj\n' + value + b'\nendobj\n')
            offsets.append(len(payload))
            decoded = b'\x00' + bytes(4) + b'\xff\xff'
            for offset in offsets[1:]:
                decoded += b'\x01' + offset.to_bytes(4, 'big') + bytes(2)
            if oversized:
                decoded += bytes(8 * 1024 * 1024)
            compressed = zlib.compress(decoded)
            payload.extend(b'4 0 obj\n<< /Type /XRef /Size 5 /Root 1 0 R /W [1 4 2] /Index [0 5] /Filter /FlateDecode /Length ' + str(len(compressed)).encode() + b' >>\nstream\n' + compressed + b'\nendstream\nendobj\nstartxref\n' + str(offsets[4]).encode() + b'\n%%EOF\n')
            return bytes(payload)
        before = get_configuration()
        self.validate('compressed.pdf', compressed_xref_pdf())
        self.assertEqual(get_configuration(), before)
        with self.assertRaises(ValidationError):
            self.validate('compressed-bomb.pdf', compressed_xref_pdf(oversized=True))
        self.assertEqual(get_configuration(), before)

    def test_stream_reset_after_content_error(self):
        upload = SimpleUploadedFile('fake.pdf', b'%PDF-1.4\nnot a real PDF')
        with self.assertRaises(ValidationError):
            validate_document(upload)
        self.assertEqual(upload.tell(), 0)

    def test_safe_name_keeps_unicode_and_removes_paths_controls(self):
        self.assertEqual(safe_original_name('C:\\fakepath\\История.pdf'), 'История.pdf')
        self.assertEqual(safe_original_name('../Проект\r\n.pdf'), 'Проект.pdf')
        self.assertLessEqual(len(safe_original_name('а' * 500 + '.docx')), 180)
