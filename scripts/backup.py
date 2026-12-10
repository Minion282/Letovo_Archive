#!/usr/bin/env python3
"""Take a consistent PostgreSQL + private-file backup with Compose."""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

parser = argparse.ArgumentParser(description='Резервная копия с краткой остановкой веб-сервиса.')
parser.add_argument('--project', required=True)
parser.add_argument('--env-file', default='.env')
parser.add_argument('--production', action='store_true')
parser.add_argument('--output', required=True, help='Новый, ещё не существующий каталог копии.')
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
prefix = ['docker', 'compose', '--env-file', args.env_file, '-p', args.project, '-f', 'compose.yaml']
if args.production:
    prefix.extend(['-f', 'compose.production.yaml'])
backup_path = Path(args.output).resolve()
backup_path.mkdir(mode=0o700, parents=True, exist_ok=False)

def run(arguments, **kwargs):
    return subprocess.run(prefix + arguments, cwd=root, check=True, **kwargs)

def digest(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()

run(['stop', 'web'])
try:
    with (backup_path / 'database.dump').open('wb') as handle:
        run(['exec', '-T', 'db', 'sh', '-c', 'exec pg_dump --format=custom --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"'], stdout=handle)
    with subprocess.Popen(prefix + ['cp', '-a', 'web:/app/private_media/.', '-'], cwd=root, stdout=subprocess.PIPE) as process:
        with gzip.open(backup_path / 'files.tar.gz', 'wb') as handle:
            shutil.copyfileobj(process.stdout, handle, length=1024 * 1024)
        if process.wait() != 0:
            raise subprocess.CalledProcessError(process.returncode, process.args)
    manifest = {'created_at': datetime.now(timezone.utc).isoformat(), 'source_project': args.project, 'files': {name: digest(backup_path / name) for name in ('database.dump', 'files.tar.gz')}}
    (backup_path / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
finally:
    run(['start', 'web'])
print(f'Копия готова: {backup_path}. Проверьте восстановление в отдельном экземпляре.')
