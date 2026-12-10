#!/usr/bin/env python3
"""Report deterministic checksums of database-referenced private files."""
import hashlib
import json
import os
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()
from archive.models import ArchiveSettings
from research.models import WorkDraft, WorkImage, WorkVersion

report = []
missing = False
from research.storage_references import referenced_file_fields
for model, field_name in referenced_file_fields():
    for record in model.objects.order_by('pk').iterator():
        field = getattr(record, field_name)
        if not field:
            continue
        try:
            with field.open('rb') as handle:
                digest = hashlib.file_digest(handle, 'sha256').hexdigest()
            report.append({'model': model.__name__, 'id': str(record.pk), 'sha256': digest})
        except (OSError, ValueError):
            missing = True
            report.append({'model': model.__name__, 'id': str(record.pk), 'missing': True})
print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2))
sys.exit(1 if missing else 0)
