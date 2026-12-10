# Браузерная проверка V1.2

Для обычного запуска продукта достаточно Docker Desktop. **Python на компьютере нужен только для необязательной автоматизации Playwright ниже.** Используйте отдельное локальное демо с вымышленными данными; сценарии не предназначены своему рабочему архиву.

Текущие сценарии:

- `scripts/browser_hierarchy_v12.py` — организация, разделы, обязательные описания, категории/темы, публичные страницы, подтверждённое логическое удаление и мобильные экраны. Создаёт и удаляет только собственную дополнительную структуру.
- `scripts/browser_editor_v12.py` — текст без основного файла, встроенное изображение, замечания к тексту/изображению/смешанному выделению, доработка и отметка исправлений, восстановление проверенного текста, повторная отправка и публикация. Создаёт новую учебную работу.

Историческая инструкция V1.1 сохранена в [browser-v1.1.md](browser-v1.1.md). Старые сценарии не подтверждают новую иерархию и редактор V1.2.

## Подготовка

В корне проекта установите Python 3.12 и зависимости проверки. Само приложение и PostgreSQL остаются в Docker.

macOS/Linux:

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

Можно вместо этого указать путь к установленному системному Chromium. На минимальном Linux понадобятся его системные зависимости. При новом терминале задайте `CHROMIUM_PATH` снова.

## Отдельный экземпляр

Создайте новый проект, не используемый ранее для пользовательского демо или старого сценария. Скрипты ожидают исходные вымышленные аккаунты и два раздела `seed_demo` V1.2.

macOS/Linux:

```bash
.venv/bin/python scripts/init_env.py --output .env.browser-v12 --port 8007 --demo
docker compose --env-file .env.browser-v12 -p ivr-browser-v12 up -d --build --wait
docker compose --env-file .env.browser-v12 -p ivr-browser-v12 exec -T web python manage.py seed_demo --noinput
BROWSER_BASE_URL=http://127.0.0.1:8007 .venv/bin/python scripts/browser_hierarchy_v12.py
BROWSER_BASE_URL=http://127.0.0.1:8007 .venv/bin/python scripts/browser_editor_v12.py
```

PowerShell:

```powershell
.venv\Scripts\python.exe scripts/init_env.py --output .env.browser-v12 --port 8007 --demo
docker compose --env-file .env.browser-v12 -p ivr-browser-v12 up -d --build --wait
docker compose --env-file .env.browser-v12 -p ivr-browser-v12 exec -T web python manage.py seed_demo --noinput
$env:BROWSER_BASE_URL = 'http://127.0.0.1:8007'
.venv\Scripts\python.exe scripts/browser_hierarchy_v12.py
.venv\Scripts\python.exe scripts/browser_editor_v12.py
```

Оба сценария ограничены localhost/127.0.0.1. Пароли демо берутся из явного набора [demo/README.md](../demo/README.md), установочный токен в отчёт не выводится. Иерархию и редактор можно проверять последовательно в этом изолированном экземпляре; для полностью чистого повторения создайте другой проект, env и порт, не удаляя пользовательские данные.

## Результаты

- Иерархия: `work/browser-hierarchy-v12.json` и `docs/screenshots-v1.2/archive-*.png`.
- Редактор: `work/document-browser/result.json` и `docs/screenshots-v1.2/editor-*.png`.

Сценарий редактора сохраняет новую работу и её историю; `seed_demo` не отменяет эти изменения. Снимки в исходниках могут быть обновлены новым запуском. Отчёт об фактически выполненных проверках текущего выпуска — [verification-v1.2.md](verification-v1.2.md), сценарии ручной приёмки — [acceptance-v1.2.md](acceptance-v1.2.md).

Команды подготовлены для воспроизведения. Их наличие не означает фактический запуск на Windows; подтверждённая платформа и ограничения указаны в протоколе.


> Иллюстрации прежних выпусков сохранены в их исходных ZIP ([v1](https://ivr-v1-code-download-f24c7.rainylake23.chatgpt.site/ivr-v1-source.zip), [v1.2](https://ivr-v1-code-download-f24c7.rainylake23.chatgpt.site/ivr-v1.2-source.zip)). В комплекте V1.6 находятся только актуальные иллюстрации; прежние упомянутые пути ищите внутри соответствующего архива.
