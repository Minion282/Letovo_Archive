#!/usr/bin/env python3
"""Create a local, exclusive environment file without disclosing its values."""
import argparse
import os
from pathlib import Path
import secrets

parser = argparse.ArgumentParser(description='Создать файл окружения со случайными секретами.')
parser.add_argument('--output', default='.env', help='Новый файл окружения (не перезаписывается).')
parser.add_argument('--port', type=int, default=8000, help='Локальный порт веб-интерфейса.')
parser.add_argument('--demo', action='store_true', help='Явно включить отладку и локальное демо.')
args = parser.parse_args()
if not 1024 <= args.port <= 65535:
    parser.error('Порт должен быть от 1024 до 65535.')
base = Path(__file__).resolve().parents[1]
source = (base / '.env.example').read_text(encoding='utf-8')
values = {'SECRET_KEY': secrets.token_urlsafe(64), 'POSTGRES_PASSWORD': secrets.token_urlsafe(32), 'SETUP_TOKEN': secrets.token_urlsafe(32), 'WEB_PORT': str(args.port), 'CSRF_TRUSTED_ORIGINS': f'http://localhost:{args.port},http://127.0.0.1:{args.port}'}
if args.demo:
    values.update(DEBUG='1', DEMO_MODE='1')
lines = []
for line in source.splitlines():
    key = line.partition('=')[0]
    lines.append(f'{key}={values[key]}' if key in values else line)
path = Path(args.output)
try:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    parser.error('Файл уже существует. Выберите новое имя; существующие секреты не изменены.')
with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
    handle.write('\n'.join(lines) + '\n')
print(f'Создан {path}. Секреты сохранены только в файле. Не добавляйте его в Git.')
