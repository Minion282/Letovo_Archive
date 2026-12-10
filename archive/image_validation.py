"""Bounded validation and private storage names for organization logos."""
import io
import re
import unicodedata
import uuid
import warnings
from pathlib import PurePosixPath

from django.core.exceptions import ValidationError
from PIL import Image

MAX_LOGO_BYTES = 2 * 1024 * 1024
MAX_LOGO_DIMENSION = 4096
MAX_LOGO_PIXELS = 16_000_000
MIME_TYPES = {
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.webp': 'image/webp',
}
FORMAT_EXTENSIONS = {'PNG': {'.png'}, 'JPEG': {'.jpg', '.jpeg'}, 'WEBP': {'.webp'}}


def _safe_original_name(value):
    name = unicodedata.normalize('NFC', str(value or '').replace('\\', '/')).rsplit('/', 1)[-1]
    name = ''.join(char for char in name if unicodedata.category(char)[0] != 'C')
    name = re.sub(r'[<>:"/\\|?*]', '_', name).strip(' .')
    suffix = PurePosixPath(name).suffix
    return name if len(name) <= 180 else name[:180 - len(suffix)] + suffix


def validate_logo(upload):
    """Check real bytes, extension and resource limits, always rewinding the file."""
    name = _safe_original_name(getattr(upload, 'name', ''))
    extension = PurePosixPath(name).suffix.lower()
    try:
        if extension not in MIME_TYPES:
            raise ValidationError('Для логотипа допустимы только PNG, JPEG и WebP. SVG не поддерживается.', code='invalid_logo')
        if getattr(upload, 'size', 0) > MAX_LOGO_BYTES:
            raise ValidationError('Размер логотипа не должен превышать 2 МиБ.', code='invalid_logo')
        upload.seek(0)
        data = upload.read(MAX_LOGO_BYTES + 1)
        if not data:
            raise ValidationError('Нельзя загрузить пустой логотип.', code='invalid_logo')
        if len(data) > MAX_LOGO_BYTES:
            raise ValidationError('Размер логотипа не должен превышать 2 МиБ.', code='invalid_logo')
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                actual_format = image.format
                if actual_format not in FORMAT_EXTENSIONS or extension not in FORMAT_EXTENSIONS[actual_format]:
                    raise ValidationError('Содержимое логотипа не соответствует расширению PNG, JPEG или WebP.', code='invalid_logo')
                width, height = image.size
                if width < 1 or height < 1 or width > MAX_LOGO_DIMENSION or height > MAX_LOGO_DIMENSION or width * height > MAX_LOGO_PIXELS:
                    raise ValidationError('Размеры логотипа не должны превышать 4096 × 4096 пикселей и 16 миллионов пикселей в сумме.', code='invalid_logo')
                if getattr(image, 'n_frames', 1) != 1:
                    raise ValidationError('Используйте статичный логотип без анимации.', code='invalid_logo')
                image.verify()
            # verify() checks the container; load() also rejects incomplete pixel data.
            with Image.open(io.BytesIO(data)) as image:
                image.load()
    except ValidationError:
        raise
    except Exception as error:
        raise ValidationError('Логотип повреждён или не является корректным изображением PNG, JPEG либо WebP.', code='invalid_logo') from error
    finally:
        try:
            upload.seek(0)
        except (AttributeError, OSError, ValueError):
            pass
    metadata = {'mime_type': MIME_TYPES[extension], 'extension': extension, 'original_name': name}
    upload.validated_logo = metadata
    return metadata


def logo_upload_path(instance, filename):
    """Use only a trusted raster extension and a fresh, non-user-controlled key."""
    extension = PurePosixPath(str(filename or '')).suffix.lower()
    file_field = getattr(instance, 'logo', None)
    uploaded = getattr(file_field, '_file', None)
    metadata = getattr(uploaded, 'validated_logo', None)
    if metadata:
        extension = metadata['extension']
    if extension not in MIME_TYPES:
        raise ValidationError('Неподдерживаемый формат логотипа.', code='invalid_logo')
    return f'organization-logos/{uuid.uuid4().hex}{extension}'
