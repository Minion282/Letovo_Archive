# Обновление с 1.9.3 до 1.9.4

## GitHub из Windows PowerShell

Сохраните ZIP в «Загрузки». Команды клонируют ветку `main` в отдельную папку, копируют файлы выпуска и отправляют коммит на GitHub.

```powershell
$ErrorActionPreference = 'Stop'
$zip = Join-Path $env:USERPROFILE 'Downloads\ivr-v1.9.4-source.zip'
$release = Join-Path $env:TEMP ('letovo-v194-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
Expand-Archive -LiteralPath $zip -DestinationPath $release
$source = Join-Path $release 'ivr-v1'
$repo = Join-Path $release 'Letovo_Archive'

git clone --branch main --single-branch https://github.com/Minion282/Letovo_Archive.git $repo
if ($LASTEXITCODE -ne 0) { throw 'Не удалось клонировать репозиторий.' }
Set-Location -LiteralPath $repo
if ((Get-Content -LiteralPath VERSION -Raw).Trim() -ne '1.9.3') { throw 'Для этого обновления требуется версия 1.9.3.' }

$files = @(
    'CHANGELOG.md'
    'README.md'
    'VERSION'
    'docs/update-v1.9.4.md'
    'research/moderator_students.py'
    'research/test_moderator_students_v185.py'
    'static/research-design.css'
    'templates/research/moderator_students.html'
)
foreach ($file in $files) {
    Copy-Item -LiteralPath (Join-Path $source $file) -Destination (Join-Path $repo $file)
}
git add -- $files
if ($LASTEXITCODE -ne 0) { throw 'Не удалось добавить файлы в Git.' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Проверьте изменения перед коммитом.' }
git commit -m 'Release 1.9.4'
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

Обновите статические файлы и перезапустите приложение штатным способом. Если статические файлы собираются отдельной командой, выполните её в действующем окружении Django.

```bash
python manage.py collectstatic --noinput
```
