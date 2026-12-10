#!/usr/bin/env python3
"""Restore only into an independent fresh Compose project."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

parser = argparse.ArgumentParser(description='Восстановить копию в отдельный свежий экземпляр.')
parser.add_argument('--project', required=True, help='Новое имя проекта, отличное от источника копии.')
parser.add_argument('--env-file', required=True, help='Отдельный файл окружения с новым локальным портом.')
parser.add_argument('--backup', required=True)
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
source = Path(args.backup).resolve()
manifest = json.loads((source / 'manifest.json').read_text(encoding='utf-8'))
if args.project == manifest['source_project']:
    parser.error('Имя проекта совпадает с источником. Требуется отдельный свежий экземпляр.')
for name in ('database.dump', 'files.tar.gz'):
    with (source / name).open('rb') as handle:
        actual = hashlib.file_digest(handle, 'sha256').hexdigest()
    if actual != manifest['files'][name]:
        parser.error(f'Не совпала контрольная сумма: {name}. Восстановление не начато.')
prefix = ['docker', 'compose', '--env-file', args.env_file, '-p', args.project, '-f', 'compose.yaml']

def run(arguments, **kwargs):
    return subprocess.run(prefix + arguments, cwd=root, check=True, **kwargs)

run(['up', '-d', '--wait', 'db'])
check = run(['exec', '-T', 'db', 'sh', '-c', 'exec psql --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" -Atc "SELECT NOT EXISTS (SELECT 1 FROM pg_tables WHERE schemaname=\'public\')"'], capture_output=True, text=True)
if check.stdout.strip() != 't':
    parser.error('В целевой БД уже есть таблицы приложения. Данные не изменены; выберите свежий проект.')
run(['create', 'web'])
with subprocess.Popen(prefix + ['cp', 'web:/app/private_media/.', '-'], cwd=root, stdout=subprocess.PIPE) as process:
    with tarfile.open(fileobj=process.stdout, mode='r|') as archive:
        target_has_files = False
        for member in archive:
            target_has_files = target_has_files or not member.isdir()
    # Consume tar padding before waiting for Docker's streaming copy.
    with open(os.devnull, 'wb') as sink:
        shutil.copyfileobj(process.stdout, sink)
    if process.wait() != 0:
        raise subprocess.CalledProcessError(process.returncode, process.args)
if target_has_files:
    parser.error('В целевом томе уже есть файлы. Данные не изменены; выберите свежий проект.')
with (source / 'database.dump').open('rb') as handle:
    run(['exec', '-T', 'db', 'sh', '-c', 'exec pg_restore --exit-on-error --no-owner --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"'], stdin=handle)
with subprocess.Popen(prefix + ['cp', '-a', '-', 'web:/app/private_media'], cwd=root, stdin=subprocess.PIPE) as process:
    with gzip.open(source / 'files.tar.gz', 'rb') as handle:
        shutil.copyfileobj(handle, process.stdin, length=1024 * 1024)
    process.stdin.close()
    if process.wait() != 0:
        raise subprocess.CalledProcessError(process.returncode, process.args)
run(['up', '-d', '--wait', 'web'])
run(['exec', '-T', 'web', 'python', 'scripts/check_storage.py'])
print('Восстановление завершено. Откройте отдельный порт, проверьте запись и скачайте её файл.')
