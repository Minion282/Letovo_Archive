# Обновление до 1.9.3

Инструкция подходит при обновлении с 1.9.1 или 1.9.2. Миграция `accounts.0006_moderator_requests` добавляет поля заявки и сохраняет действующие назначения. При переходе с 1.9.1 также применяется миграция видимости категорий. Файлы Docker Compose, Dockerfile и параметры запуска совпадают с 1.9.1.

## GitHub из Windows PowerShell

Скачайте архив в «Загрузки». Блок клонирует ветку `main` в отдельную папку, копирует файлы выпуска и отправляет новый коммит в GitHub.

```powershell
$zip = Join-Path $env:USERPROFILE 'Downloads\ivr-v1.9.3-source.zip'
$release = Join-Path $env:TEMP ('letovo-v193-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
Expand-Archive -LiteralPath $zip -DestinationPath $release -ErrorAction Stop
$source = Join-Path $release 'ivr-v1'
$repo = Join-Path $release 'Letovo_Archive'

git clone --branch main --single-branch https://github.com/Minion282/Letovo_Archive.git $repo
if ($LASTEXITCODE -ne 0) { throw 'Не удалось клонировать репозиторий.' }
Set-Location -LiteralPath $repo -ErrorAction Stop
$currentVersion = (Get-Content -LiteralPath VERSION -Raw).Trim()
if ($currentVersion -notin @('1.9.1', '1.9.2')) { throw "Для этой инструкции нужна версия 1.9.1 или 1.9.2. Сейчас $currentVersion." }

$files = @(
    'CHANGELOG.md'
    'README.md'
    'VERSION'
    'accounts/forms.py'
    'accounts/migrations/0006_moderator_requests.py'
    'accounts/models.py'
    'accounts/scope.py'
    'accounts/services.py'
    'accounts/test_divisions.py'
    'accounts/test_moderator_requests.py'
    'accounts/test_planning_v16.py'
    'accounts/test_profile.py'
    'accounts/test_reader_v17.py'
    'accounts/tests.py'
    'accounts/urls.py'
    'accounts/views.py'
    'archive/forms.py'
    'archive/migrations/0009_section_visibility.py'
    'archive/models.py'
    'archive/urls.py'
    'archive/views.py'
    'docs/update-v1.9.2.md'
    'docs/update-v1.9.3.md'
    'guard/middleware.py'
    'research/access.py'
    'research/dashboard.py'
    'research/edit_views.py'
    'research/forms.py'
    'research/management/commands/seed_demo.py'
    'research/models.py'
    'research/services.py'
    'research/test_concurrency.py'
    'research/test_dashboard.py'
    'research/test_demo.py'
    'research/test_divisions.py'
    'research/test_document.py'
    'research/test_editor.py'
    'research/test_editorial_races.py'
    'research/test_moderation_v14.py'
    'research/test_review_fields_v185.py'
    'research/test_revision.py'
    'research/test_security_v16.py'
    'research/test_security_v17.py'
    'research/test_topic_assignment_v192.py'
    'research/test_workflow_v16.py'
    'research/tests.py'
    'research/views.py'
    'static/accounts-design.css'
    'templates/accounts/connect.html'
    'templates/accounts/join_division.html'
    'templates/accounts/moderator_request.html'
    'templates/accounts/moderator_reset.html'
    'templates/accounts/register.html'
    'templates/accounts/user_detail.html'
    'templates/accounts/users.html'
    'templates/archive/classification.html'
    'templates/research/decision.html'
    'templates/research/detail.html'
    'templates/research/edit.html'
    'templates/research/index.html'
)
foreach ($file in $files) {
    Copy-Item -LiteralPath (Join-Path $source $file) -Destination (Join-Path $repo $file) -ErrorAction Stop
}
git add -- $files
if ($LASTEXITCODE -ne 0) { throw 'Не удалось добавить файлы в Git.' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Проверьте изменения перед коммитом.' }
git commit -m 'Release 1.9.3'
if ($LASTEXITCODE -ne 0) { throw 'Коммит не создан. Проверьте сообщение Git.' }
git push origin main
```

## Школьный сервер

После отправки на GitHub выполните обновление в существующей папке репозитория.

```bash
git status --short
git pull --ff-only origin main &&
cat VERSION
```

В действующем окружении Django школьного сервера примените миграцию и перезапустите приложение штатной командой. Если штатный процесс уже применяет миграции, используйте его.

```bash
python manage.py migrate --noinput
```
