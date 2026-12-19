# Обновление с 1.9.5 до 1.9.6

## GitHub из Windows PowerShell

Сохраните ZIP в «Загрузки». Команды клонируют ветку `main` в отдельную папку, копируют файлы выпуска и отправляют коммит на GitHub.

```powershell
$ErrorActionPreference = 'Stop'
$zip = Join-Path $env:USERPROFILE 'Downloads\ivr-v1.9.6-source.zip'
$release = Join-Path $env:TEMP ('letovo-v196-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
Expand-Archive -LiteralPath $zip -DestinationPath $release
$source = Join-Path $release 'ivr-v1'
$repo = Join-Path $release 'Letovo_Archive'

git clone --branch main --single-branch https://github.com/Minion282/Letovo_Archive.git $repo
if ($LASTEXITCODE -ne 0) { throw 'Не удалось клонировать репозиторий.' }
Set-Location -LiteralPath $repo
if ((Get-Content -LiteralPath VERSION -Raw).Trim() -ne '1.9.5') { throw 'Для этого обновления требуется версия 1.9.5.' }

$files = @(
    'CHANGELOG.md'
    'README.md'
    'VERSION'
    'docs/update-v1.9.6.md'
    'research/access.py'
    'research/dashboard.py'
    'research/forms.py'
    'research/migrations/0013_approved_waiting_for_topic.py'
    'research/models.py'
    'research/services.py'
    'research/test_topic_assignment_v192.py'
    'research/urls.py'
    'research/views.py'
    'static/document-editor.css'
    'templates/research/decision.html'
    'templates/research/detail.html'
    'templates/research/finish_publication.html'
)
foreach ($file in $files) {
    Copy-Item -LiteralPath (Join-Path $source $file) -Destination (Join-Path $repo $file)
}
git add -- $files
if ($LASTEXITCODE -ne 0) { throw 'Не удалось добавить файлы в Git.' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Проверьте изменения перед коммитом.' }
git commit -m 'Release 1.9.6'
if ($LASTEXITCODE -ne 0) { throw 'Коммит не создан. Проверьте сообщение Git.' }
git push origin main
```

## Школьный сервер

После отправки на GitHub откройте папку `Letovo_Archive` на сервере и обновите её.

```bash
git status --short
git pull --ff-only origin main &&
cat VERSION
```

Миграция `research.0013_approved_waiting_for_topic` добавляет стадию одобрения в ожидании темы.

Примените миграции и обновите статические файлы в действующем окружении Django. Затем перезапустите приложение штатной командой.

```bash
python manage.py migrate --noinput
python manage.py collectstatic --noinput
```
