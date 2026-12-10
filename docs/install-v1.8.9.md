# Первая установка V1.8.9 в Windows

Если приложение уже работает, используйте [обновление с резервной копией](update-v1.8.9.md). Эта инструкция предназначена для новой установки.

## Что установить

Нужен Docker Desktop с Docker Compose v2 (2.24.4 или новее), WSL 2 и режимом Linux containers. Python, Django и PostgreSQL отдельно в Windows не требуются: они работают в контейнерах.

Если Docker Desktop ещё нет, откройте PowerShell от имени администратора:

```powershell
wsl --install
```

Перезагрузите Windows, если система попросит. Затем установите Docker Desktop:

```powershell
winget install --exact --id Docker.DockerDesktop --accept-package-agreements --accept-source-agreements
```

Если команда `winget` недоступна, скачайте Docker Desktop для Windows с [официального сайта](https://www.docker.com/products/docker-desktop/).

Запустите Docker Desktop, завершите первоначальную настройку и дождитесь запуска Engine. Далее используйте обычный PowerShell. Если Docker Desktop уже установлен и работает, начните со следующего блока.

## Проверить Docker

```powershell
$ErrorActionPreference = "Stop"
docker version
if ($LASTEXITCODE -ne 0) { throw "Запустите Docker Desktop и дождитесь готовности Engine." }
docker compose version
if ($LASTEXITCODE -ne 0) { throw "Нужен Docker Desktop с Docker Compose v2." }
$dockerOS = docker info --format '{{.OSType}}'
if ($LASTEXITCODE -ne 0 -or $dockerOS -ne "linux") { throw "В Docker Desktop включите Linux containers." }
```

## Распаковать архив

Скачайте `ivr-v1.8.9-source.zip` в папку «Загрузки». Если браузер изменил имя ZIP, исправьте `$newZip`. Все следующие блоки выполняйте последовательно в одном окне PowerShell.

```powershell
$composeProject = "ivr"
$projects = @(docker compose ls --all --format json | ConvertFrom-Json)
if ($LASTEXITCODE -ne 0) { throw "Не удалось получить список проектов Docker." }
if ($projects | Where-Object { $_.Name -eq $composeProject }) { throw "Проект ivr уже существует. Используйте инструкцию обновления вместо новой установки." }
$newZip = Join-Path $env:USERPROFILE "Downloads\ivr-v1.8.9-source.zip"
if (-not (Test-Path -LiteralPath $newZip -PathType Leaf)) { throw "Не найден архив. Проверьте newZip." }
$installPath = Join-Path ([Environment]::GetFolderPath("MyDocuments")) "ivr-v1.8.9"
if (Test-Path -LiteralPath $installPath) { throw "Папка установки уже существует. Выберите новое значение installPath." }
Expand-Archive -LiteralPath $newZip -DestinationPath $installPath
Set-Location -LiteralPath (Join-Path $installPath "ivr-v1")
if (-not (Test-Path -LiteralPath .\compose.yaml)) { throw "Не найден compose.yaml. Проверьте, что скачан архив приложения." }
```

## Создать настройки

Генератор создаст `.env` со случайными секретами и откажется перезаписывать существующий файл.

```powershell
docker run --rm --mount "type=bind,source=$($PWD.Path),target=/app" --workdir /app python:3.12.14-slim-bookworm python scripts/init_env.py
if ($LASTEXITCODE -ne 0) { throw "Не удалось создать настройки. При сетевой ошибке Docker повторите этот блок после восстановления соединения." }
notepad .env
```

В открытом файле скопируйте значение `SETUP_TOKEN` для первого создания куратора. Закройте Блокнот. Содержимое `.env` содержит секреты; сохраняйте этот файл при обновлениях.

## Собрать и запустить

```powershell
docker compose -p $composeProject config --quiet
if ($LASTEXITCODE -ne 0) { throw "Проверьте настройки .env." }
docker compose -p $composeProject up --build -d --wait
if ($LASTEXITCODE -ne 0) { throw "Запуск не завершился. Выполните docker compose -p $composeProject logs --tail=80 migrate web." }
docker compose -p $composeProject ps
docker compose -p $composeProject exec -T web cat VERSION
if ($LASTEXITCODE -ne 0) { throw "Не удалось проверить версию." }
Start-Process "http://localhost:8000/"
```

Версия должна быть **1.8.9**. Сервис `migrate` со статусом `Exited (0)` — нормальное состояние: он завершил миграции, затем запустился `web`.

На сайте создайте первого куратора с `SETUP_TOKEN`, затем укажите название и описание организации, оформление и разделы. Для темы «Летово» выберите её в настройках организации. Демо-данные автоматически не загружаются. После успешного создания куратора очистите значение `SETUP_TOKEN` в `.env` через Блокнот и примените изменение:

```powershell
docker compose -p $composeProject up -d --force-recreate web
```

Для дальнейшего обычного запуска из той же папки:

```powershell
docker compose -p ivr up -d --wait
```

Для остановки с сохранением данных:

```powershell
docker compose -p ivr stop
```

[Что изменилось](changes-v1.8.9.md) · [Отчёт проверки](verification-v1.8.9.md) · [Обновление прежней версии](update-v1.8.9.md).
