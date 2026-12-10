# Обновление до V1.8.9 в Windows

[Описание изменений](changes-v1.8.9.md). Скачайте `ivr-v1.8.9-source.zip`. Все блоки выполняйте последовательно в одном окне PowerShell. Сохраните прежний `.env`, имя Compose-проекта и тома.

## Обновление уже запущенного архива в PowerShell

Эти действия предназначены существующему локальному проекту **`ivr`** с настройками по умолчанию: пользователь и база PostgreSQL называются `ivr`. Если у базы другие имя или пользователь, измените значения после `-U` и `-d` в команде `pg_dump`. Сохраните прежние имя Compose-проекта, `.env` и тома.

Запустите Docker Desktop в режиме Linux containers. Откройте обычный PowerShell. Все блоки выполняйте последовательно в одном окне; при ошибке остановитесь на этом блоке. Сначала команда найдёт папку существующего проекта, поэтому начинать в его каталоге не требуется. Если проект называется иначе, замените `"ivr"` в `$composeProject` на своё имя из `docker compose ls --all`. Не создавайте новый проект вместо прежнего и не запускайте генератор окружения повторно.

### 1. Найти существующий проект

```powershell
$ErrorActionPreference = "Stop"
$composeProject = "ivr"
$projects = @(docker compose ls --all --format json | ConvertFrom-Json)
if ($LASTEXITCODE -ne 0) { throw "Проверьте, что Docker Desktop запущен." }
$existingProject = $projects | Where-Object { $_.Name -eq $composeProject }
if (-not $existingProject) {
    docker compose ls --all
    throw "Проект не найден. Укажите его прежнее имя в composeProject и повторите блок."
}
$configPath = ([string]$existingProject.ConfigFiles -split ",")[0].Trim()
if (-not (Test-Path -LiteralPath $configPath -PathType Leaf)) {
    throw "Старая папка перемещена или удалена. Найдите прежние compose.yaml и .env перед обновлением."
}
$projectPath = (Get-Item -LiteralPath $configPath).DirectoryName
Set-Location -LiteralPath $projectPath
if (-not (Test-Path -LiteralPath .\compose.yaml)) { throw "В прежней папке не найден compose.yaml." }
if (-not (Test-Path -LiteralPath .\.env)) { throw "Не найден прежний .env. Не создавайте новые секреты при обновлении." }
Write-Host "Папка приложения: $projectPath"
```

### 2. Проверить пакет и сделать согласованную копию

Сначала проверяются скачанный ZIP и работающий проект; пакет распаковывается до остановки приложения. Если браузер изменил имя или папку загрузки, исправьте `$newZip` в блоке ниже. Копия создаётся **рядом с папкой проекта**, чтобы файлы и секреты не попали в контекст сборки нового образа. Web временно остановлен, PostgreSQL продолжает работать. Двоичный дамп копируется средствами Docker, без перенаправления `>` в PowerShell.

```powershell
$ErrorActionPreference = "Stop"
if (-not (Test-Path -LiteralPath .\compose.yaml)) { throw "Откройте PowerShell в существующей папке приложения." }
if (-not (Test-Path -LiteralPath .env)) { throw "Не найден существующий .env. Не создавайте новые секреты при обновлении." }
$projectPath = $PWD.Path
$newZip = Join-Path $env:USERPROFILE "Downloads\ivr-v1.8.9-source.zip"
if (-not (Test-Path -LiteralPath $newZip -PathType Leaf)) { throw "Не найден новый ZIP. Проверьте его имя и папку загрузки." }
$runningServices = @(docker compose -p $composeProject ps --status running --services)
if ($LASTEXITCODE -ne 0 -or $runningServices -notcontains "db" -or $runningServices -notcontains "web") { throw "Не найден работающий проект ivr с db и web. Проверьте имя проекта; не создавайте новый вместо существующего." }
$incomingPath = Join-Path $env:TEMP ("ivr-update-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
Expand-Archive -LiteralPath $newZip -DestinationPath $incomingPath
$newSource = Join-Path $incomingPath "ivr-v1"
if (-not (Test-Path (Join-Path $newSource "compose.yaml"))) { throw "Не найдена папка нового приложения." }
if (Test-Path (Join-Path $newSource ".env")) { throw "Архив содержит .env. Не заменяйте свои секреты." }
$envHashBefore = (Get-FileHash -LiteralPath .env -Algorithm SHA256).Hash
$backupPath = Join-Path (Split-Path $projectPath -Parent) ("ivr-backup-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
New-Item -ItemType Directory -Path $backupPath | Out-Null

docker compose -p $composeProject stop web
if ($LASTEXITCODE -ne 0) { throw "Web не остановлен. Не переходите к резервному копированию." }
docker compose -p $composeProject exec -T db pg_dump -U ivr -d ivr -Fc -f /tmp/ivr-before-v189.dump
if ($LASTEXITCODE -ne 0) { throw "Дамп не создан. Не переходите к обновлению." }

docker compose -p $composeProject cp db:/tmp/ivr-before-v189.dump (Join-Path $backupPath "database.dump")
if ($LASTEXITCODE -ne 0) { throw "Не удалось скопировать дамп." }

docker compose -p $composeProject cp web:/app/private_media/. (Join-Path $backupPath "files")
if ($LASTEXITCODE -ne 0) { throw "Не удалось скопировать файлы." }

Copy-Item -LiteralPath .env -Destination (Join-Path $backupPath ".env")
$sourceBackup = Join-Path $backupPath "source-before-update"
New-Item -ItemType Directory -Path $sourceBackup | Out-Null
Get-ChildItem -LiteralPath $projectPath -Force | Where-Object { $_.Name -notin @(".git", ".venv", "work", "node_modules", "private_media", "staticfiles", "output", "backup", "backups") -and ($_.Name -eq ".env.example" -or $_.Name -notlike ".env*") } | Copy-Item -Destination $sourceBackup -Recurse -Force
Get-ChildItem -Force $backupPath
```

В копии должны быть `database.dump`, папка `files`, `.env` и `source-before-update`. Последняя сохраняет прежние исходники для согласованного отката. Копия содержит закрытые файлы и секреты — храните её у оператора. При ошибке остановитесь; старое приложение можно вернуть в работу командой `docker compose -p $composeProject start web`, пока исходники ещё не заменены.

### 3. Заменить исходный код

ZIP `ivr-v1.8.9-source.zip` уже проверен и распакован блоком резервного копирования. Его верхняя папка `ivr-v1` доступна через `$newSource`. В том же окне PowerShell замените исходники:

```powershell
Get-ChildItem -LiteralPath $newSource -Force | Copy-Item -Destination $projectPath -Recurse -Force
Set-Location $projectPath
if ((Get-FileHash -LiteralPath .env -Algorithm SHA256).Hash -ne $envHashBefore) { throw "Файл .env изменился. До запуска восстановите его из созданной копии." }
```

Новый ZIP не содержит рабочего `.env`; существующие секреты остаются на месте. Сравнение SHA-256 подтверждает, что файл окружения не изменился; его содержимое не выводится. Переменные `$projectPath`, `$newSource`, `$backupPath` и `$envHashBefore` сохраняются между блоками: выполняйте все шаги в одном окне PowerShell. Не удаляйте папку проекта и не копируйте в неё чужой демонстрационный `.env`.

### 4. Собрать, применить миграции и открыть

```powershell
docker compose -p $composeProject config --quiet
if ($LASTEXITCODE -ne 0) { throw "Проверьте конфигурацию до запуска." }

docker compose -p $composeProject up --build -d --wait
if ($LASTEXITCODE -ne 0) { throw "Запуск не завершился. Откройте журналы migrate и web." }

docker compose -p $composeProject ps
docker compose -p $composeProject exec -T web cat VERSION
if ($LASTEXITCODE -ne 0) { throw "Не удалось прочитать версию приложения." }
docker compose -p $composeProject logs --tail=80 migrate web
Start-Process "http://localhost:8000/"
```

Сервис `migrate` проверяет и применяет необходимые миграции до запуска `web`; его `Exited (0)` — нормальное состояние. Проверка `cat VERSION` должна вывести **1.8.9**. Войдите существующим аккаунтом. Задайте двум столбцам ширину 100 и 180: таблица должна занимать 280 пикселей, а не весь лист. Проверьте черновик, проверку и опубликованную работу. На отдельной ненужной работе проверьте кнопку «Удалить работу»: сначала отмените удаление, затем подтвердите. Для уже удалённой работы старая ссылка должна возвращать страницу «Не найдено». Полное обновление страницы браузера: **Ctrl+F5**.

Команда `down --volumes` при обновлении **не нужна**: она удалит БД и файлы. Имя в `$composeProject` должно остаться прежним, иначе Compose создаст другой независимый пустой экземпляр. Демо нельзя подмешивать в существующий архив.


При обновлении с версии ниже V1.8.6 применяется миграция `archive.0008_unlimited_divisions`, которая удаляет старый лимит из PostgreSQL. Данные разделов, участия, работы и коды сохраняются. Если после обновления созданы более пяти неудалённых разделов, обратная миграция к старой схеме остановится без удаления данных. Для полного отката используйте согласованную резервную копию до обновления.

При обновлении с V1.8.8 применяется `research.0010_permanent_work_deletion`: добавляется учёт удалённых идентификаторов и разрешается удаление истории только вместе со всей работой. Обычное обновление не удаляет ни одной работы. Отдельные отправленные версии и решения остаются защищены от изменения и удаления. Резервные копии не очищаются при удалении работы через сайт; восстановление из них выполняет оператор. Для первой установки используйте [инструкцию установки](install-v1.8.9.md).
