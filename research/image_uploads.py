"""Decode and re-encode bounded inline images without retaining metadata."""
import io
import warnings
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, UnidentifiedImageError

from .validators import safe_original_name


def clean_image(upload):
    maximum = getattr(settings, 'MAX_INLINE_IMAGE_BYTES', 5 * 1024 * 1024)
    try:
        upload.seek(0)
        if getattr(upload, 'size', 0) > maximum:
            raise ValidationError('Изображение должно быть не больше 5 МиБ.')
        data = upload.read(maximum + 1)
        if not data or len(data) > maximum:
            raise ValidationError('Изображение пустое или превышает ограничение 5 МиБ.')
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                if probe.format not in {'JPEG', 'PNG', 'WEBP'}:
                    raise ValidationError('Допустимы изображения JPEG, PNG и WEBP.')
                if getattr(probe, 'n_frames', 1) != 1 or probe.width > 6000 or probe.height > 6000 or probe.width * probe.height > 20000000:
                    raise ValidationError('Изображение должно быть статичным, до 6000 пикселей по стороне и до 20 миллионов пикселей.')
                probe.verify()
            with Image.open(io.BytesIO(data)) as source:
                source.load()
                # Fresh pixel-only image drops EXIF, comments, profiles and other metadata.
                mode = 'RGBA' if 'A' in source.getbands() or 'transparency' in source.info else 'RGB'
                source = source.convert(mode)
                output_image = Image.new(mode, source.size)
                output_image.paste(source)
                target = io.BytesIO()
                format_name = 'PNG' if mode == 'RGBA' else 'JPEG'
                if format_name == 'JPEG':
                    output_image.save(target, format='JPEG', quality=90, optimize=True)
                else:
                    output_image.save(target, format='PNG', optimize=True)
                encoded = target.getvalue()
                if len(encoded) > maximum:
                    raise ValidationError('После безопасной обработки изображение превышает 5 МиБ. Уменьшите его размер.')
                suffix = '.png' if format_name == 'PNG' else '.jpg'
                return {'content': ContentFile(encoded, name=uuid4().hex + suffix), 'mime_type':'image/png' if suffix == '.png' else 'image/jpeg', 'width':source.width, 'height':source.height, 'original_name':safe_original_name(upload.name)}
    except ValidationError:
        raise
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValidationError('Не удалось прочитать изображение. Используйте корректный JPEG, PNG или WEBP.')
    finally:
        try:
            upload.seek(0)
        except (OSError, ValueError):
            pass
