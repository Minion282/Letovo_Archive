from datetime import datetime, timedelta, timezone
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from research.models import WorkDraft, WorkVersion, WorkImage
from archive.models import ArchiveSettings


class Command(BaseCommand):
    help = 'Показать файлы без ссылок; --delete удаляет только старые неиспользуемые файлы. Остановите записи в архив перед удалением.'

    def add_arguments(self, parser):
        parser.add_argument('--delete', action='store_true')
        parser.add_argument('--minimum-age-hours', type=int, default=24)

    def handle(self, *args, **options):
        if options['minimum_age_hours'] < 1:
            raise CommandError('Минимальный возраст должен быть не менее 1 часа.')
        root = Path(settings.MEDIA_ROOT).resolve()
        from research.storage_references import referenced_file_fields
        references = referenced_file_fields()
        referenced = set()
        for model, field in references:
            referenced.update(model.objects.exclude(**{field:''}).values_list(field, flat=True))
        cutoff = datetime.now(timezone.utc) - timedelta(hours=options['minimum_age_hours'])
        count = 0
        if not root.exists():
            self.stdout.write('Хранилище пусто.')
            return
        for path in sorted(root.rglob('*')):
            if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root):
                continue
            relative = path.relative_to(root).as_posix()
            if relative in referenced or datetime.fromtimestamp(path.stat().st_mtime,timezone.utc) > cutoff:
                continue
            # Keep references from drafts, immutable history, inline images and branding.
            if any(model.objects.filter(**{field:relative}).exists() for model, field in references):
                continue
            if options['delete']:
                path.unlink()
            self.stdout.write(('Удалён: ' if options['delete'] else 'Кандидат: ') + relative)
            count += 1
        self.stdout.write(f"{'Удалено' if options['delete'] else 'Найдено без удаления'}: {count}")
