# Браузерная проверка V1.8.9

Обычному приложению достаточно Docker Desktop. Python и Playwright ниже нужны только для проверки. Используйте отдельный локальный экземпляр с вымышленными данными, своим именем Compose-проекта и портом. В рабочем архиве эти сценарии запускать не нужно.

Текущий сценарий — `scripts/browser_tables_delete_v189.py`: реальные пиксельные ширины, узкая и широкая таблицы, все этапы публикации и постоянное удаление учеником и куратором. Он создаёт вымышленные работы и удаляет именно их. Также сохранён `scripts/browser_contract_v188.py` для совместимости предыдущих исправлений: проверка кода регистрации, боковые настройки, смена типа работы, обязательность файла и прежние замечания. Сценарии временно отключают требование фотографии карточки и восстанавливают настройку при выходе. Запускайте их **последовательно** и только в изолированном тестовом экземпляре.

## Подготовка

macOS/Linux, из корня исходников:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python scripts/init_env.py --output .env.qa189 --port 8008 --demo
docker compose --env-file .env.qa189 -p ivr-qa189 up -d --build --wait
docker compose --env-file .env.qa189 -p ivr-qa189 exec -T web python manage.py seed_demo --noinput
IVR_QA_ALLOW_FIXTURES=1 BROWSER_BASE_URL=http://127.0.0.1:8008 .venv/bin/python scripts/browser_tables_delete_v189.py
IVR_QA_ALLOW_FIXTURES=1 BROWSER_BASE_URL=http://127.0.0.1:8008 .venv/bin/python scripts/browser_contract_v188.py
```

PowerShell:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m playwright install chromium
.venv\Scripts\python.exe scripts/init_env.py --output .env.qa189 --port 8008 --demo
docker compose --env-file .env.qa189 -p ivr-qa189 up -d --build --wait
docker compose --env-file .env.qa189 -p ivr-qa189 exec -T web python manage.py seed_demo --noinput
$env:IVR_QA_ALLOW_FIXTURES = '1'
$env:BROWSER_BASE_URL = 'http://127.0.0.1:8008'
.venv\Scripts\python.exe scripts/browser_tables_delete_v189.py
.venv\Scripts\python.exe scripts/browser_contract_v188.py
```

При повторении используйте уже подготовленный изолированный экземпляр либо новое имя проекта, env-файл и порт. Генератор не заменяет существующий env-файл. На Linux могут понадобиться системные библиотеки Chromium. `CHROMIUM_PATH` позволяет указать собственный Chromium; иначе используется установленный браузер Playwright или системный Chromium.

Результат записывается в `work/tables-delete-v189/result.json` и `work/contract-v188/result.json`. `status: passed` означает успешное выполнение; `javascript_errors` должен быть пустым. Работы и их история остаются в тестовом экземпляре. Сценарии прежних выпусков предназначались их интерфейсам или специальным наборам данных; они сохранены как исторические инструменты и не заменяют текущую проверку.

Серверные тесты, ограничения окружения и результаты фактически выполненного аудита: [verification-v1.8.9.md](verification-v1.8.9.md). PowerShell-команды подготовлены для Windows, но текущий аудит выполняется в Linux.
