"""Bounded, local structural validation for the three supported document formats."""
import io
import re
import stat
import struct
import unicodedata
import zipfile
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from defusedxml import ElementTree
from django.conf import settings
from django.core.exceptions import ValidationError
from pypdf import PdfReader, apply_configuration
from pypdf.generic import StreamObject

MIME_TYPES = {
    '.pdf': 'application/pdf',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
}
MAX_ZIP_ENTRIES = 2048
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_XML_BYTES = 8 * 1024 * 1024
MAX_XML_READ_BYTES = 12 * 1024 * 1024
CONTENT_TYPES_NS = 'http://schemas.openxmlformats.org/package/2006/content-types'
REL_NS = 'http://schemas.openxmlformats.org/package/2006/relationships'
MAIN_TYPES = {
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml',
    '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml',
}
MAIN_ROOTS = {
    '.docx': {
        '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}document',
        '{http://purl.oclc.org/ooxml/wordprocessingml/main}document',
    },
    '.pptx': {
        '{http://schemas.openxmlformats.org/presentationml/2006/main}presentation',
        '{http://purl.oclc.org/ooxml/presentationml/main}presentation',
    },
}
OFFICE_RELATIONSHIPS = {
    'http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument',
    'http://purl.oclc.org/ooxml/officeDocument/relationships/officeDocument',
}


def safe_original_name(name):
    """Retain a readable Unicode basename, never a path or a header control."""
    name = unicodedata.normalize('NFC', str(name or '').replace('\\', '/')).rsplit('/', 1)[-1]
    name = ''.join(char for char in name if unicodedata.category(char)[0] != 'C')
    name = re.sub(r'[<>:"/\\|?*]', '_', name).strip(' .')
    if not name:
        name = 'document'
    suffix = PurePosixPath(name).suffix
    if len(name) > 180:
        name = name[:180 - len(suffix)] + suffix
    return name


def _reject(message='Файл повреждён или его содержимое не соответствует выбранному формату.'):
    raise ValidationError(message, code='invalid_document')


def _parse_bounded_pdf(data):
    if not re.match(br'%PDF-(?:1\.[0-9]|2\.0)(?:\r\n|\r|\n|\s)', data[:20]):
        _reject('Файл не содержит корректный заголовок PDF.')
    if b'%%EOF' not in data[-4096:] or b'startxref' not in data[-4096:]:
        _reject('Файл PDF не содержит корректную завершающую структуру.')

    class BoundedReader(PdfReader):
        object_reads = 0
        decoded_structure_bytes = 0
        decoded_structure_ids = None

        def cache_indirect_object(self, generation, idnum, obj):
            if len(self.resolved_objects) >= 20000:
                _reject('PDF содержит слишком много объектов.')
            if self.decoded_structure_ids is None:
                self.decoded_structure_ids = set()
            identity = (generation, idnum)
            if isinstance(obj, StreamObject) and identity not in self.decoded_structure_ids:
                stream_type = obj.get('/Type')
                if stream_type in ('/XRef', '/ObjStm'):
                    if stream_type == '/ObjStm':
                        count = obj.get('/N')
                        if not isinstance(count, int) or not 0 <= count <= 10000:
                            _reject('PDF содержит слишком много объектов в потоке.')
                    self.decoded_structure_ids.add(identity)
                    self.decoded_structure_bytes += len(obj.get_data())
                    if self.decoded_structure_bytes > 24 * 1024 * 1024:
                        _reject('Структура сжатого PDF превышает допустимый объём.')
            return super().cache_indirect_object(generation, idnum, obj)

        def get_object(self, indirect_reference):
            self.object_reads += 1
            if self.object_reads > 20000:
                _reject('Слишком сложная структура PDF. Сохраните более простой документ.')
            return super().get_object(indirect_reference)

    reader = BoundedReader(io.BytesIO(data), strict=True, root_object_recovery_limit=100, xref_stream_maximum_entries=20000)
    if reader.is_encrypted:
        _reject('PDF с шифрованием не поддерживается. Загрузите документ без пароля.')
    if sum(len(objects) for objects in reader.xref.values()) > 20000:
        _reject('PDF содержит слишком много объектов.')
    root = reader.trailer['/Root']
    if root.get('/Type') != '/Catalog' or '/Pages' not in root:
        _reject('Не найдена структура страниц PDF.')
    page_root = root['/Pages']
    if page_root.get('/Type') != '/Pages':
        _reject('Некорректная структура страниц PDF.')
    claimed_count = page_root.get('/Count')
    if not isinstance(claimed_count, int) or not 1 <= claimed_count <= 5000:
        _reject('PDF должен содержать от 1 до 5000 страниц.')
    stack = [(page_root, 0)]
    seen = set()
    page_count = 0
    node_count = 0
    while stack:
        node, depth = stack.pop()
        node_count += 1
        if node_count > 10000 or depth > 50:
            _reject('Слишком сложная структура страниц PDF.')
        reference = getattr(node, 'indirect_reference', None)
        identity = (reference.idnum, reference.generation) if reference else id(node)
        if identity in seen:
            _reject('Структура страниц PDF содержит цикл или повтор.')
        seen.add(identity)
        if node.get('/Type') == '/Page':
            page_count += 1
        elif node.get('/Type') == '/Pages':
            children = node.get('/Kids')
            if not isinstance(children, list) or len(children) > 5000:
                _reject('Некорректный список страниц PDF.')
            for child in children:
                child = child.get_object()
                if not hasattr(child, 'get'):
                    _reject('Некорректная страница PDF.')
                stack.append((child, depth + 1))
        else:
            _reject('Некорректная структура страниц PDF.')
    if page_count != claimed_count:
        _reject('Число страниц PDF не соответствует его структуре.')


def _bounded_pdf(data):
    # The public configuration scope uses ContextVar, isolating concurrent requests.
    # Content streams and document text are never requested by this validator.
    maximum_stream_bytes = 8 * 1024 * 1024
    with apply_configuration(
        maximum_declared_stream_length=25 * 1024 * 1024,
        array_based_stream_maximum_output_length=maximum_stream_bytes,
        array_maximum_element_count=10000,
        dictionary_maximum_element_count=10000,
        jbig2_maximum_output_length=maximum_stream_bytes,
        lzw_maximum_output_length=maximum_stream_bytes,
        run_length_maximum_output_length=maximum_stream_bytes,
        zlib_maximum_output_length=maximum_stream_bytes,
        zlib_maximum_recovery_input_length=100000,
        brotli_maximum_output_length=maximum_stream_bytes,
        stream_filters_maximum_length=4,
        stream_decoding_work_maximum_length=24 * 1024 * 1024,
        stream_parsing_work_maximum_count=100000,
        flate_maximum_columns=10000,
        flate_maximum_row_length=100000,
        jbig2dec_binary=None,
    ):
        _parse_bounded_pdf(data)


def _part_name(name, allow_root=False):
    if allow_root and name.startswith('/'):
        name = name[1:]
    if not name or name.startswith('/') or '\\' in name or ':' in name:
        _reject('Пакет Office содержит небезопасный путь.')
    parts = name.rstrip('/').split('/')
    if any(part in ('', '.', '..') for part in parts):
        _reject('Пакет Office содержит небезопасный путь.')
    if any(unicodedata.category(char)[0] == 'C' for char in name):
        _reject('Пакет Office содержит недопустимое имя части.')
    return name


def _check_zip_directory(data):
    # Check EOCD before ZipFile constructs its in-memory entry collection.
    if not data.startswith(b'PK\x03\x04'):
        _reject('Файл Office не является корректным пакетом Open XML.')
    position = data.rfind(b'PK\x05\x06', max(0, len(data) - 65557))
    if position < 0 or position + 22 > len(data):
        _reject('Не найден каталог пакета Office.')
    _, disk, cd_disk, disk_count, count, size, offset, comment_size = struct.unpack_from('<4s4H2LH', data, position)
    if disk or cd_disk or disk_count != count or count > MAX_ZIP_ENTRIES or count == 0:
        _reject('Пакет Office содержит слишком много частей или разделён на тома.')
    if position + 22 + comment_size != len(data) or offset + size > position:
        _reject('Повреждён каталог пакета Office.')


def _bounded_openxml(data, extension):
    _check_zip_directory(data)
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        entries = package.infolist()
        if not 1 <= len(entries) <= MAX_ZIP_ENTRIES:
            _reject('Пакет Office содержит слишком много частей.')
        names = {}
        total = 0
        intervals = []
        for entry in entries:
            name = _part_name(entry.orig_filename)
            if entry.orig_filename != entry.filename:
                _reject('Пакет Office содержит недопустимое имя части.')
            key = unicodedata.normalize('NFC', name).casefold()
            if key in names:
                _reject('Пакет Office содержит повторяющиеся или конфликтующие имена частей.')
            names[key] = name
            mode = entry.external_attr >> 16
            if entry.flag_bits & (1 | 64 | 8192) or stat.S_ISLNK(mode):
                _reject('Зашифрованные части и символьные ссылки в Office не поддерживаются.')
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                _reject('Неподдерживаемый способ сжатия пакета Office.')
            total += entry.file_size
            if total > MAX_UNCOMPRESSED_BYTES or entry.file_size > MAX_UNCOMPRESSED_BYTES:
                _reject('Слишком большой объём распакованных данных Office.')
            if entry.file_size > 1024 * 1024 and entry.file_size > max(entry.compress_size, 1) * 1000:
                _reject('Недопустимая степень сжатия пакета Office.')
            # Inspect local headers without decompressing unrelated document parts.
            offset = entry.header_offset
            if offset < 0 or offset + 30 > len(data):
                _reject('Повреждён заголовок части Office.')
            local = struct.unpack_from('<4s5H3L2H', data, offset)
            signature, _, flags, compression, _, _, _, _, _, name_size, extra_size = local
            content_offset = offset + 30 + name_size + extra_size
            content_end = content_offset + entry.compress_size
            if signature != b'PK\x03\x04' or flags != entry.flag_bits or compression != entry.compress_type or content_end > package.start_dir:
                _reject('Заголовки и каталог пакета Office не согласованы.')
            raw_name = data[offset + 30:offset + 30 + name_size]
            encoding = 'utf-8' if flags & 2048 else 'cp437'
            if raw_name.decode(encoding) != entry.orig_filename:
                _reject('Имена в заголовках пакета Office не согласованы.')
            intervals.append((offset, content_end))
            lowered_name = name.casefold()
            if 'vbaproject' in lowered_name or 'vbadata' in lowered_name:
                _reject('Документы Office с макросами не поддерживаются.')
        intervals.sort()
        if any(previous[1] > following[0] for previous, following in zip(intervals, intervals[1:])):
            _reject('Части пакета Office перекрываются.')
        consumed = 0

        def read_xml(name, limit=MAX_XML_BYTES):
            nonlocal consumed
            try:
                entry = package.getinfo(name)
            except KeyError:
                _reject('В пакете Office отсутствуют обязательные части.')
            if entry.file_size > limit or consumed + entry.file_size > MAX_XML_READ_BYTES:
                _reject('Метаданные пакета Office превышают допустимый объём.')
            with package.open(entry) as stream:
                payload = stream.read(min(limit, MAX_XML_READ_BYTES - consumed) + 1)
            consumed += len(payload)
            if len(payload) > limit or consumed > MAX_XML_READ_BYTES:
                _reject('Метаданные пакета Office превышают допустимый объём.')
            root = ElementTree.fromstring(payload, forbid_dtd=True, forbid_entities=True, forbid_external=True)
            if sum(1 for _ in root.iter()) > 150000:
                _reject('Слишком сложная структура XML в пакете Office.')
            return root

        content_types = read_xml('[Content_Types].xml', 1024 * 1024)
        if content_types.tag != f'{{{CONTENT_TYPES_NS}}}Types':
            _reject('Некорректное объявление типов содержимого Office.')
        overrides = {}
        defaults = set()
        for child in content_types:
            content_type = child.attrib.get('ContentType', '')
            lowered_type = content_type.casefold()
            if any(marker in lowered_type for marker in ('macroenabled', 'vbaproject', 'vbadata')):
                _reject('Документы Office с макросами не поддерживаются.')
            if child.tag == f'{{{CONTENT_TYPES_NS}}}Override':
                path = _part_name(unquote(child.attrib.get('PartName', '')), allow_root=True)
                key = unicodedata.normalize('NFC', path).casefold()
                if key in overrides:
                    _reject('Пакет Office содержит конфликтующие объявления частей.')
                overrides[key] = content_type
            elif child.tag == f'{{{CONTENT_TYPES_NS}}}Default':
                default_extension = child.attrib.get('Extension', '').casefold()
                if not default_extension or default_extension in defaults:
                    _reject('Пакет Office содержит конфликтующие типы содержимого.')
                defaults.add(default_extension)
            else:
                _reject('Некорректное объявление типов содержимого Office.')
        if any(value in MAIN_TYPES.values() and value != MAIN_TYPES[extension] for value in overrides.values()):
            _reject('Содержимое Office не соответствует расширению файла.')
        relationships = read_xml('_rels/.rels', 1024 * 1024)
        if relationships.tag != f'{{{REL_NS}}}Relationships':
            _reject('Некорректные связи пакета Office.')
        main_relationships = []
        relationship_ids = set()
        for relation in relationships:
            if relation.tag != f'{{{REL_NS}}}Relationship':
                _reject('Некорректная связь пакета Office.')
            relation_id = relation.attrib.get('Id')
            if not relation_id or relation_id in relationship_ids:
                _reject('Повторяющиеся идентификаторы связей Office.')
            relationship_ids.add(relation_id)
            if relation.attrib.get('Type') in OFFICE_RELATIONSHIPS:
                main_relationships.append(relation)
        if len(main_relationships) != 1:
            _reject('Не найдена единственная основная часть документа Office.')
        main_relation = main_relationships[0]
        target = main_relation.attrib.get('Target', '')
        parsed_target = urlsplit(target)
        if main_relation.attrib.get('TargetMode', 'Internal') != 'Internal' or parsed_target.scheme or parsed_target.netloc or parsed_target.query or parsed_target.fragment:
            _reject('Основная часть Office должна находиться внутри пакета.')
        main_path = _part_name(unquote(target), allow_root=True)
        if overrides.get(unicodedata.normalize('NFC', main_path).casefold()) != MAIN_TYPES[extension]:
            _reject('Объявленная основная часть Office не соответствует расширению файла.')
        document = read_xml(main_path)
        if document.tag not in MAIN_ROOTS[extension]:
            _reject('Основная часть Office не соответствует выбранному формату.')
        if extension == '.docx':
            namespace = document.tag.split('}')[0] + '}'
            if document.find(namespace + 'body') is None:
                _reject('В документе Word отсутствует основное содержимое.')


def validate_document(upload):
    """Validate extension, actual bytes and bounded structure; reset the stream."""
    name = safe_original_name(getattr(upload, 'name', ''))
    extension = PurePosixPath(name).suffix.casefold()
    if extension not in MIME_TYPES:
        _reject('Допустимы только файлы PDF, DOCX и PPTX.')
    limit = settings.MAX_UPLOAD_BYTES
    if getattr(upload, 'size', 0) > limit:
        _reject(f'Размер файла не должен превышать {limit / 1024 / 1024:g} МиБ.')
    try:
        upload.seek(0)
        data = upload.read(limit + 1)
        if not data:
            _reject('Нельзя загрузить пустой файл.')
        if len(data) > limit:
            _reject(f'Размер файла не должен превышать {limit / 1024 / 1024:g} МиБ.')
        if extension == '.pdf':
            _bounded_pdf(data)
        else:
            _bounded_openxml(data, extension)
    except ValidationError:
        raise
    except Exception as exc:
        # Parser diagnostics may contain user-controlled data; do not expose them.
        raise ValidationError('Файл повреждён или не соответствует формату PDF, DOCX либо PPTX.', code='invalid_document') from exc
    finally:
        upload.seek(0)
    result = {'mime_type': MIME_TYPES[extension], 'original_name': name}
    upload.validated_metadata = result
    return result
