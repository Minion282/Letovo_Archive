# Обновление до 1.9.1

Docker Compose, Dockerfile и параметры запуска совпадают с 1.9.0. Миграция `research.0011_withdrawal_requests` добавляет таблицу запросов. Примените её в существующей базе архива после обновления кода.

## GitHub из Windows PowerShell

Скачайте архив в «Загрузки». Свежая копия ветки `main` унаследует формат SHA-256 и историю GitHub. Блок копирует файлы выпуска и сохраняет их в новом коммите.

```powershell
$zip = Join-Path $env:USERPROFILE 'Downloads\ivr-v1.9.1-source.zip'
$release = Join-Path $env:TEMP ('letovo-v191-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
Expand-Archive -LiteralPath $zip -DestinationPath $release -ErrorAction Stop
$source = Join-Path $release 'ivr-v1'
$repo = Join-Path $release 'Letovo_Archive'

git clone --branch main --single-branch https://github.com/Minion282/Letovo_Archive.git $repo
if ($LASTEXITCODE -ne 0) { throw 'Не удалось клонировать репозиторий.' }
Set-Location $repo
git rev-parse --show-object-format

$files = @(
    'CHANGELOG.md'
    'README.md'
    'VERSION'
    'archive/views.py'
    'docs/update-v1.9.1.md'
    'research/access.py'
    'research/dashboard.py'
    'research/deletion.py'
    'research/migrations/0011_withdrawal_requests.py'
    'research/models.py'
    'research/services.py'
    'research/test_deletion_v189.py'
    'research/test_likes_sort_v17.py'
    'research/test_withdrawal_requests.py'
    'research/urls.py'
    'research/views.py'
    'research/withdrawal_views.py'
    'scripts/browser_tables_delete_v189.py'
    'templates/research/detail.html'
    'templates/research/index.html'
    'templates/research/public_detail.html'
    'templates/research/publication_action.html'
    'templates/research/withdrawal_request.html'
    'templates/research/withdrawal_requests.html'
)
foreach ($file in $files) {
    Copy-Item -LiteralPath (Join-Path $source $file) -Destination (Join-Path $repo $file) -ErrorAction Stop
}
git add -- $files
if ($LASTEXITCODE -ne 0) { throw 'Не удалось добавить файлы в Git.' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Проверьте изменения перед коммитом.' }
git diff --cached --stat
git commit -m 'Release 1.9.1'
if ($LASTEXITCODE -ne 0) { throw 'Коммит не создан. Проверьте сообщение Git.' }
git push origin main
```

## Школьный сервер

После отправки на GitHub выполните следующий блок в существующей папке репозитория на ветке `main`. Если `git status --short` показывает локальные правки в обновляемых файлах, сначала сохраните их отдельно.

```bash
git status --short
git fetch origin main &&
git merge-base --is-ancestor HEAD FETCH_HEAD &&
git pull --ff-only origin main &&
cat VERSION
```

После появления `1.9.1` выполните миграцию в действующем окружении Django школьного сервера и перезапустите приложение штатной командой. Если штатный процесс обновления уже применяет миграции, используйте его.

```bash
python manage.py migrate --noinput
```
