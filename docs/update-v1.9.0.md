# Обновление до 1.9.0

Файлы Docker Compose, Dockerfile, конфигурация приложения и зависимости совпадают с 1.8.9. Миграций базы данных в этой версии нет. Работы, пользователи и описание архива хранятся на сервере и используют его существующую базу данных.

## GitHub из Windows PowerShell

Сохраните `ivr-v1.9.0-source.zip` в «Загрузки». Команды создают отдельную папку, клонируют текущую ветку `main` и переносят только файлы, изменённые в 1.9.0. Git унаследует SHA-256 от репозитория.

```powershell
$releaseZip = Join-Path $env:USERPROFILE 'Downloads\ivr-v1.9.0-source.zip'
$releaseDir = Join-Path $env:TEMP ('letovo-v190-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
if (-not (Test-Path -LiteralPath $releaseZip)) { throw "Укажите путь к архиву в переменной releaseZip." }
Expand-Archive -LiteralPath $releaseZip -DestinationPath $releaseDir -ErrorAction Stop
$sourceDir = Join-Path $releaseDir 'ivr-v1'
$checkout = Join-Path $releaseDir 'Letovo_Archive'

git clone --branch main --single-branch https://github.com/Minion282/Letovo_Archive.git $checkout
if ($LASTEXITCODE -ne 0) { throw 'Клонирование не завершилось.' }
Set-Location $checkout
git rev-parse --show-object-format

$files = @(
    'CHANGELOG.md'
    'README.md'
    'VERSION'
    'docs/update-v1.9.0.md'
    'research/assets.py'
    'research/assets_views.py'
    'scripts/browser_assets_v16.py'
    'static/research-assets.css'
    'static/research-assets.js'
    'templates/archive/division_detail.html'
    'templates/archive/home.html'
    'templates/base.html'
    'templates/includes/division_title.html'
    'templates/research/assets_cover_controls.html'
    'templates/research/assets_cover_editor.html'
    'templates/research/assets_editor.html'
)
foreach ($file in $files) {
    Copy-Item -LiteralPath (Join-Path $sourceDir $file) -Destination (Join-Path $checkout $file) -ErrorAction Stop
}
git add -- $files
if ($LASTEXITCODE -ne 0) { throw 'Git не добавил файлы.' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Проверьте изменения перед коммитом.' }
git diff --cached --stat
git commit -m 'Release 1.9.0'
if ($LASTEXITCODE -ne 0) { throw 'Коммит не создан. Проверьте сообщение Git.' }
git push origin main
if ($LASTEXITCODE -ne 0) { throw 'Отправка не завершилась. Проверьте сообщение Git.' }
```

## Школьный сервер

Выполните из существующей папки репозитория. Сначала проверьте, что открыта ветка `main` и её `origin` указывает на `Minion282/Letovo_Archive`.

```bash
git branch --show-current
git remote get-url origin
git status --short
```

Если в статусе видны вручную перенесённые правки шаблонов, сохраните их в отдельной записи `stash`. Они уже включены в выпуск. Выполните блок в Bash.

```bash
templates=(templates/base.html templates/archive/home.html templates/archive/division_detail.html)
if [ -f templates/includes/division_title.html ]; then
  templates+=(templates/includes/division_title.html)
fi
git -c user.name='Архив Летово' -c user.email=archive@localhost stash push --include-untracked -m 'Шаблоны перед обновлением до 1.9.0' -- "${templates[@]}"
git status --short
```

После отправки коммита на GitHub получите обновление. Проверка предка подтверждает, что серверную ветку можно продвинуть вперёд без коммита слияния.

```bash
git fetch origin main &&
git merge-base --is-ancestor HEAD FETCH_HEAD &&
git pull --ff-only origin main &&
cat VERSION
```

Если проверка предка возвращает ошибку, на сервере другая история коммитов. Перед обновлением согласуйте эти коммиты с веткой `main`. Запись `stash` сохраняется для просмотра локальных правок.

После появления `1.9.0` пересоберите статические файлы через `python manage.py collectstatic --noinput` в действующем окружении Django и перезапустите приложение привычной командой школьного сервера. Если школьный запуск уже выполняет сборку статики, достаточно штатного обновления сервиса. В редакторе появится окно 16:9 с ползунком масштаба и кнопкой «Применить обрезку».
