# Воспроизведение браузерной проверки

Здесь два самостоятельных сценария Playwright/Chromium. Они изменяют вымышленные данные и используют отдельные браузерные контексты гостя, куратора, ученика и модератора. Оба разрешают только `localhost`/`127.0.0.1`.

- `scripts/browser_acceptance.py` начинает с **пустого архива**, регистрирует куратора и участников, настраивает классификацию и проходит весь исходный процесс публикации.
- `scripts/browser_v11.py` начинает со **свежей, ещё не изменённой демонстрации `seed_demo`**, проверяет дополнения V1.1 и меняет в ней данные, включая email ученика.

Не запускайте эти сценарии в своём рабочем архиве и не используйте один экземпляр для обоих. Повторный запуск требует ещё одного нового проекта, env-файла и порта: повторная команда `seed_demo` не отменяет изменения предыдущей проверки.

## Подготовка средств проверки

Для обычного запуска продукта достаточно Docker Desktop; **Python на компьютере требуется только для этой необязательной автоматизации браузера**. Подготовьте Python 3.12 и Docker Compose. Команды выполняются в корне исходников рядом с `compose.yaml`.

macOS / Linux:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m playwright install chromium
export CHROMIUM_PATH="$(.venv/bin/python -c 'from playwright.sync_api import sync_playwright; p=sync_playwright().start(); print(p.chromium.executable_path); p.stop()')"
```

PowerShell:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m playwright install chromium
$env:CHROMIUM_PATH = & .venv\Scripts\python.exe -c "from playwright.sync_api import sync_playwright; p=sync_playwright().start(); print(p.chromium.executable_path); p.stop()"
```

Явный `CHROMIUM_PATH` выбирает установленный браузер Playwright и делает оба сценария переносимыми, в том числе в Windows. Если используете уже установленный системный Chromium, укажите его полный путь вместо этой команды. На минимальном Linux могут потребоваться системные зависимости Chromium по инструкции Playwright. При запуске в новом терминале задайте переменную повторно.

## Полный процесс на пустом архиве

`scripts/browser_acceptance.py`: чистый архив → куратор → настройка и классификация → регистрация модератора и ученика → одобрение и назначение → PPTX → возврат → DOCX → возврат → PDF → публикация → гостевое скачивание → снятие и восстановление → поиск и мобильный экран.

Скрипт ожидает вводную страницу и отказывается продолжать, если архив уже настроен. Он читает установочный токен прямо из указанного локального env-файла, не выводит его и не сохраняет в отчёте.

macOS / Linux:

```bash
.venv/bin/python scripts/init_env.py --output .env.browser --port 8004
docker compose --env-file .env.browser -p ivr-browser up -d --build --wait
BROWSER_BASE_URL=http://127.0.0.1:8004 BROWSER_ENV_FILE=.env.browser .venv/bin/python scripts/browser_acceptance.py
```

PowerShell:

```powershell
.venv\Scripts\python.exe scripts/init_env.py --output .env.browser --port 8004
docker compose --env-file .env.browser -p ivr-browser up -d --build --wait
$env:BROWSER_BASE_URL = 'http://127.0.0.1:8004'
$env:BROWSER_ENV_FILE = '.env.browser'
.venv\Scripts\python.exe scripts/browser_acceptance.py
```

После успешной проверки отдельный `ivr-browser` содержит учебные данные и уже не является пустым. Результаты — `work/browser/result.json`, снимки — рядом в `work/browser/`.

## Дополнения V1.1 на свежем демо

Создайте **другой новый** экземпляр с `DEBUG=1` и `DEMO_MODE=1`, запустите `seed_demo` один раз и сразу выполните сценарий. До проверки не меняйте в нём профили, классификацию, работы и пароли. Не используйте существующий пользовательский `ivr-demo`.

macOS / Linux:

```bash
.venv/bin/python scripts/init_env.py --output .env.browser-v11 --port 8005 --demo
docker compose --env-file .env.browser-v11 -p ivr-browser-v11 up -d --build --wait
docker compose --env-file .env.browser-v11 -p ivr-browser-v11 exec -T web python manage.py seed_demo --noinput
BROWSER_BASE_URL=http://127.0.0.1:8005 .venv/bin/python scripts/browser_v11.py
```

PowerShell:

```powershell
.venv\Scripts\python.exe scripts/init_env.py --output .env.browser-v11 --port 8005 --demo
docker compose --env-file .env.browser-v11 -p ivr-browser-v11 up -d --build --wait
docker compose --env-file .env.browser-v11 -p ivr-browser-v11 exec -T web python manage.py seed_demo --noinput
$env:BROWSER_BASE_URL = 'http://127.0.0.1:8005'
.venv\Scripts\python.exe scripts/browser_v11.py
```

Сценарий проверяет:

- Описания разделов, несколько тем при создании и позднее, явное изменение порядка и закреплённый возврат в кабинет.
- Личный профиль, смену email с паролем, новый вход и сохранение прежнего публичного имени в неизменяемом снимке.
- Зависимый список тем, имя автора из текущего профиля, исторический год работы и работу формы без JavaScript.
- Один фильтр модератора без черновиков, отзыв ожидающей работы, немедленное закрытие прежних карточки и файла для модератора, повторную отправку новой версии.
- Публикацию нужного DOCX, год работы 2019 в каталоге, настольные и мобильные страницы без горизонтального переполнения.

Учётные данные начального демо описаны в [demo/README.md](../demo/README.md). После сценария email ученика становится `student.updated@example.test`, поэтому повторный вход исходным адресом и повторный запуск на том же демо закономерно не подходят. Результаты — `work/browser-v11/result.json`, снимки — рядом в `work/browser-v11/`.

## Протокол и повторение

Фактические результаты текущего релиза записаны отдельно в [verification-v1.1.md](verification-v1.1.md); примеры снимков — в `docs/screenshots-v1.1/`. Команды выше описывают воспроизведение, а не утверждают выполнение на конкретном Windows-компьютере.

Для повторной проверки выберите новые имена проекта/env-файла и свободный порт, изменив их во всех командах соответствующего сценария. Обычные остановка и запуск сохраняют тестовые данные; они не возвращают экземпляр в пустое состояние. Не удаляйте тома рабочего архива ради повторения браузерного теста.


> Иллюстрации прежних выпусков сохранены в их исходных ZIP ([v1](https://ivr-v1-code-download-f24c7.rainylake23.chatgpt.site/ivr-v1-source.zip), [v1.1](https://ivr-v1-code-download-f24c7.rainylake23.chatgpt.site/ivr-v1.1-source.zip)). В комплекте V1.6 находятся только актуальные иллюстрации; прежние упомянутые пути ищите внутри соответствующего архива.
