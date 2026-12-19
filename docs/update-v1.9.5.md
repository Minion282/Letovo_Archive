# Обновление с 1.9.4 до 1.9.5

## GitHub из Windows PowerShell

Сохраните ZIP в «Загрузки». Команды клонируют ветку `main` в отдельную папку, копируют файлы выпуска и отправляют коммит на GitHub.

```powershell
$ErrorActionPreference = 'Stop'
$zip = Join-Path $env:USERPROFILE 'Downloads\ivr-v1.9.5-source.zip'
$release = Join-Path $env:TEMP ('letovo-v195-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
Expand-Archive -LiteralPath $zip -DestinationPath $release
$source = Join-Path $release 'ivr-v1'
$repo = Join-Path $release 'Letovo_Archive'

git clone --branch main --single-branch https://github.com/Minion282/Letovo_Archive.git $repo
if ($LASTEXITCODE -ne 0) { throw 'Не удалось клонировать репозиторий.' }
Set-Location -LiteralPath $repo
if ((Get-Content -LiteralPath VERSION -Raw).Trim() -ne '1.9.4') { throw 'Для этого обновления требуется версия 1.9.4.' }

$files = @(
    'CHANGELOG.md'
    'README.md'
    'VERSION'
    'docs/update-v1.9.5.md'
    'research/forms.py'
    'research/migrations/0012_student_current_work.py'
    'research/models.py'
    'research/moderator_students.py'
    'research/services.py'
    'research/test_moderator_students_v185.py'
    'research/urls.py'
    'research/views.py'
    'templates/research/index.html'
    'templates/research/moderator_students.html'
)
foreach ($file in $files) {
    Copy-Item -LiteralPath (Join-Path $source $file) -Destination (Join-Path $repo $file)
}
git add -- $files
if ($LASTEXITCODE -ne 0) { throw 'Не удалось добавить файлы в Git.' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Проверьте изменения перед коммитом.' }
git commit -m 'Release 1.9.5'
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

Миграция `research.0012_student_current_work` добавляет выбор текущей работы. У существующих работ отметка появится после выбора или подтверждённой отправки учеником.

Примените миграции в действующем окружении Django и перезапустите приложение штатной командой.

```bash
python manage.py migrate --noinput
```
