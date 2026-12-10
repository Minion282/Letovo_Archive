# Матрица требований и результатов V1.8.8

Проверено 140 действующих требований. При противоречии применяется последнее сообщение пользователя. Сверка — 2026-12-02T14:02:49.849521+00:00.

Проверено без исправлений: 129. Исправлено и проверено: 9. Ограничение среды: 1. Вопрос владельцу: 1.

«Проверено» означает подтверждение в указанном окружении тестами, браузерными сценариями и проверкой кода; это не утверждение о проверке всех браузеров и возможных входных данных.

## Основа и первый запуск

| ID | Требование | Результат | Проверки |
| --- | --- | --- | --- |
| R001 | Одна организация на независимый экземпляр; нет общих аккаунтов, файлов и базы с другим экземпляром. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R002 | Чистая установка без пользователей, настроек и демо; вводная с созданием архива. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R003 | До настройки закрыты каталог и регистрации учеников/модераторов по прямым ссылкам. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R004 | Первичная регистрация требует ФИО, email, подтверждённый пароль и правильный установочный токен. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R005 | Неверная форма и откат не закрывают первую регистрацию. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R006 | Секрет не попадает в URL, журналы и ответы; отсутствие токена блокирует создание куратора. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R007 | Ровно один куратор, singleton настроек, постоянный Bootstrap; конкурентно фиксируется только один куратор. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R008 | Регистрация куратора закрывается до настройки; GET/POST старой формы всегда отклоняются после успеха. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R009 | Вход, перезапуск, смена/удаление токена, обновление и восстановление не открывают регистрацию повторно. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R010 | Куратора нельзя удалить, деактивировать или заменить; административная команда восстанавливает только пароль исходного ID. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R011 | Рабочая конфигурация требует секреты и DEBUG=0; health отдаёт минимум данных. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R012 | Django LTS/PostgreSQL/Compose; закреплённые зависимости, локальные шрифты и ресурсы; нет ИИ/SaaS в работе приложения. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R013 | UTF-8, русские подписи и ошибки, кириллица/латиница; экранирование пользовательского текста. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R014 | Веб-интерфейс доступен ролям, доступны 403/404/500, пустые состояния, фокус и мобильная верстка. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R015 | Веб-контейнер без root, закрытый постоянный том файлов, порт PostgreSQL не опубликован. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R016 | Готовность БД и успешные миграции предшествуют запуску web. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R017 | Обычный restart/down/up сохраняет БД и файлы; второй Compose-проект независим. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R018 | Рабочие инструкции Windows/macOS/Linux, HTTPS, обновления, секреты, восстановление куратора и резервные копии. | Частично — ограничения среды | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json; Инструкции актуализированы, Linux/Compose проверены; Windows/macOS и внешний production-хост не запускались. |
| R019 | Идемпотентное явное демо Летово с вымышленными данными и файлами PDF/DOCX/PPTX; чистый запуск не загружает демо. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |
| R020 | Резервная копия и восстановление в отдельный экземпляр сохраняют ID, таблицы, файлы и закрытую регистрацию куратора. | Проверено | accounts/tests.py, archive/tests.py, research/test_demo.py, work/fresh-contract/b188-setup.json |

## Аккаунты и доступ

| ID | Требование | Результат | Проверки |
| --- | --- | --- | --- |
| R021 | Вход по email без учёта регистра, уникальность между ролями и при конкурентной регистрации. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R022 | Пароли проверяются валидаторами, хранятся хешированными; смена пароля доступна вошедшему пользователю. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R023 | Выход только через POST; CSRF для изменяющих запросов; роли и владельцы не задаются недоверенной формой. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R024 | ФИО, email и класс можно изменить в профиле; изменение email проверяет текущий пароль. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R025 | Ученик указывает класс/год текстом и код; до назначения сохраняет черновики, отправка блокируется. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R026 | Кандидат модератора видит статус и публичный каталог; одобрение требуется отдельно в каждом разделе. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R027 | Куратор видит пользователей, заявки, роли, активность, разделы и назначения. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R028 | Назначения и переназначения действуют отдельно по разделам и сразу меняют доступ к ожидающим работам и истории. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R029 | Старая вкладка прежнего модератора не позволяет читать закрытый файл или принять решение после переназначения. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R030 | Неактивный пользователь теряет закрытый доступ в уже открытой сессии; публичные работы сохраняются. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R031 | Перед деактивацией модератора требуется переназначить всех его учеников. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R032 | Отклонение заявки удаляет новый аккаунт модератора; судьба существующего аккаунта требует ответа Q1. | Требуется уточнение Q1 | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py; Удаление нового аккаунта проверено. Поведение существующего читателя после отказа — вопрос Q1; политика не изменена. |
| R033 | До регистрации ученика выбирается открытая категория; единственная выбирается без лишнего выбора. | Исправлено и проверено · C004 | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R034 | Планируемая тема выбирается из открытых тем категории при режиме с темами; без тем поле отсутствует. | Исправлено и проверено · C004 | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R035 | План категории/темы виден куратору при назначении модератора. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R036 | При вступлении в дополнительный раздел нужно отдельное назначение/одобрение; прежние участия сохраняются. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R037 | При входе ученика/модератора с несколькими доступными разделами открывается выбор; один выбирается автоматически. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R038 | Кнопка присоединения при одном разделе есть в профиле, при нескольких — также в выборе раздела; общей кнопки в навигации нет. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R039 | У куратора нет кнопки смены раздела; сохраняется единое управление организацией. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R040 | Модератор видит всех назначенных ему учеников, включая учеников без работ; чужие и другие разделы не раскрываются. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R041 | Роль Читатель регистрируется без кода, видит публичные работы и профиль, ставит лайки, не имеет кабинета исследований. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |
| R042 | Из профиля читатель подключается как ученик или подаёт заявку модератора по коду, сохраняя ID, пароль и лайки. | Проверено | accounts/tests.py, accounts/test_divisions.py, accounts/test_profile.py, accounts/test_planning_v16.py |

## Организация и классификация

| ID | Требование | Результат | Проверки |
| --- | --- | --- | --- |
| R043 | Настройка и редактирование архива содержат одно название и описание без дублирующих полей. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R044 | Куратор задаёт логотип, безопасную палитру, название и описание организации. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R045 | У разделов больше нет числового лимита ни в UI/ORM, ни в PostgreSQL; порядок и коды сохраняются при обновлении. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R046 | Три уровня: раздел архива → категория → тема; один режим тем задаётся для всего раздела. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R047 | Категории могут принимать работы напрямую без тем; режим выбирается при создании категории для всего раздела. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R048 | Раздел/категория/тема без непустого описания не создаются; описания и названия редактируются. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R049 | Нет дубликатов нормализованных названий в одной области; иерархия проверяется сервером. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R050 | Порядок виден и меняется понятными действиями; одинаковые позиции и устаревшие перестановки не дают случайного порядка. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R051 | Несколько тем создаются одной операцией, в том числе вместе с категорией; ошибки не дают частичного сохранения. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R052 | Удаление разделов, категорий и тем доступно в их настройках с подтверждением; сохранена история ссылок. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R053 | Архивирование закрывает новые регистрации/классификацию, сохраняя публичные работы в поиске. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R054 | Выбор темы в публикации зависит от выбранной категории и доступного раздела; чужие связи запрещены. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R055 | Куратор сначала выбирает раздел для категорий/тем и для настроек раздела; настройки организации выделены отдельно. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R056 | Куратор может повторно посмотреть действующий код без ротации; чужим ролям код недоступен. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R057 | Смена кода закрывает старый код только для новых вступлений, не меняя участников; старые хеши восстанавливаются из известного кода без ротации. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R058 | На главной описание организации и карточки разделов; отдельной страницы/кнопки «Об архиве» нет. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |
| R059 | Страница раздела показывает название, описание, категории, темы и публикации; кнопки вступления нет, есть исследования раздела. | Проверено | archive/test_hierarchy.py, archive/test_taxonomy.py, archive/test_settings_v16.py, archive/test_logo_validation.py |

## Работы и модерация

| ID | Требование | Результат | Проверки |
| --- | --- | --- | --- |
| R060 | Новая работа имеет тип Исследование или Материал; старые PROJECT читаются совместимо. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R061 | Исследование получает текст и встроенные картинки; файл не обязателен, отдельного приложения исследования нет. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R062 | Материал получает обязательный файл без текстового редактора; неполный черновик сохраняется. | Исправлено и проверено · C006 | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R063 | Название, аннотация, ключевые слова, категория, тема и год валидируются; ключевые слова очищаются от пробелов и дубликатов. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R064 | Год работы задаётся вручную для старых исследований и одинаково используется в карточке/фильтрах. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R065 | Есть выбор публичного имени из аккаунта или другого имени с подтверждением; email и класс закрыты. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R066 | Перед отправкой или прямой публикацией требуется явное согласие на публикацию содержимого/имени. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R067 | Первая отправка создаёт неизменяемый снимок и очередь назначенного модератора. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R068 | Ученик может отозвать ожидающую работу в черновик, изменить и отправить повторно. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R069 | Возврат с общим комментарием создаёт доработку; два и более цикла сохраняют прежние версии, файлы и решения. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R070 | Без выполнения всех замечаний к тексту, полям и материалам повторная отправка недоступна в UI и сервисе. | Исправлено и проверено · C006 | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R071 | Одобрение сразу публикует текущую проверенную версию; отклонение требует причину и является конечным состоянием для ученика. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R072 | Одобрение/отклонение принимают только общий комментарий; замечания к фрагментам используются при доработке. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R073 | Модератор редактирует название, аннотацию, тип, год, категорию, тему и ключевые слова в своей проверке. | Исправлено и проверено · C002, C007 | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R074 | Изменения модератора в полях видны ученику в отчёте «было / стало», с сохранением исходного снимка. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R075 | Новые замечания к полям доступны только для названия, аннотации и дополнительных материалов; к основному файлу их нет. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R076 | Ученик видит понятную кнопку «Исправлено» для замечаний к полям/материалам. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R077 | Куратор редактирует содержание и материалы любой работы, включая опубликованную; ручное сохранение даёт новую редакцию и событие. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R078 | Куратор публикует собственную работу напрямую; чужая ученическая работа проходит назначенного модератора. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R079 | Снятие и восстановление — отдельные формы; снятое исчезает из всех публичных списков/файлов, восстановление возвращает прежнюю версию. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R080 | Раздел «Сняты с публикации» есть; бесполезного раздела «Завершённые» и черновиков модератора нет. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R081 | Список работ имеет понятный единый фильтр статуса, поиск и раздел для куратора; в строках указан раздел. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R082 | Уведомления о возврате, отклонении, публикации и снятии доступны только адресату, с индикатором и отметкой прочтения. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R083 | Двойные нажатия, устаревшая версия и конкурентные решения не создают дубликаты решений/уведомлений. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R084 | Закрытые карточки, история и скачивание доступны только владельцу, куратору и текущему назначенному модератору в рамках правил. | Проверено | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |
| R085 | Если действие требует обращения к куратору, показаны его имя и email. | Исправлено и проверено · C001 | research/tests.py, research/test_workflow_v16.py, research/test_review_fields_v185.py, research/test_concurrency.py |

## Редактор

| ID | Требование | Результат | Проверки |
| --- | --- | --- | --- |
| R086 | Писать и добавлять картинки можно сразу, без отдельной кнопки подготовки черновика. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R087 | Валидный документ с текстом, форматированием и изображениями сохраняется без ошибки неподдерживаемых атрибутов. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R088 | Жирный, курсив, подчёркивание, зачёркивание, выделение и очистка оформления работают без уменьшения размера текста. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R089 | Шрифт, размер, цвет, выравнивание, межстрочный интервал, заголовки, цитаты и блок кода сохраняются при повторном открытии. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R090 | Безопасные ссылки добавляются и снимаются; исполняемые URL и произвольный HTML не исполняются. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R091 | Markdown typing/paste поддерживает заголовки, акценты, ссылки, списки, таблицы, цитаты, код, разделители; внешние изображения не подгружаются автоматически. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R092 | Списки поддерживают цифры, буквы и римские числа; вложенность цифрового списка и outdent не сбивают нумерацию. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R093 | Кнопки «Начать с» и создания задач отсутствуют; старые документы не теряют содержимое. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R094 | Изображения загружаются, вставляются из буфера и перетаскиваются; настройки открываются сразу у выбранной картинки. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R095 | Поле описания изображения и кнопки «текст до/после» убраны; клавиатурный ввод остаётся доступен. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R096 | Обтекание — Да/Нет; выбор слева/справа появляется только для Да, текст обтекает много строк и абзацы. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R097 | При Нет текст только сверху/снизу, без лишнего верхнего отступа; размер картинки сохраняется. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R098 | Свойства картинки и таблицы находятся в колонке замечаний справа; выбор актуален без перезагрузки. | Исправлено и проверено · C005 | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R099 | Таблица вставляется, редактируется и удаляется; число строк/столбцов применяется сразу. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R100 | В настройках таблицы нет общей ширины, единиц px, кнопок ± и «Изменить размер»; индивидуальные пропорции столбцов работают. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R101 | Положение таблицы слева/в центре/справа и соотношение столбцов сохраняются. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R102 | Уменьшение заполненной таблицы с подтверждением можно отменить; пустые/невалидные поля не повреждают таблицу. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R103 | Undo/Redo и быстрые клики после ввода свойств возвращают точное состояние, не теряя текст и Redo. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R104 | Ширина листа и текстовой области совпадает при создании, проверке, доработке, чтении и в истории, включая мобильную версию. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R105 | Текст/картинки для замечания выделяются жёлтым, без закрытия строки выше; фрагмент остаётся виден при вводе комментария. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R106 | Одно замечание связывает несколько несмежных текстов и картинок; промежуточный текст не помечается. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R107 | Выделение модератора корректно работает мышью и клавиатурой, в том числе на двух строках и с emoji. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R108 | Ввод модератора в тело — предложение вставки/замены/удаления; исходный документ не меняется, требуется принятие учеником. | Исправлено и проверено · C007 | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R109 | Вставка обозначается маркером «Текст модератора», выделенным голубым в палитре Летово, а не полным текстом в документе. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R110 | Замечания и предложения видны ученику сбоку от документа; общий комментарий отображается отдельно. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R111 | После выполнения замечания выделение/карточка исчезают, текст сохраняется; копию проверки можно восстановить. | Исправлено и проверено · C006 | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R112 | Принятие предложения, Undo/Redo, пересекающиеся привязки, сохранение и перезагрузка не теряют подтверждения и позиции. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R113 | Удаление целого отмеченного фрагмента сохраняется как доработка с нерешённым замечанием до галочки. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |
| R114 | Автосохранение учитывает ревизию, ошибки сети, параллельную вкладку и ручное сохранение; выбранный файл не теряется молча. | Проверено | research/test_document.py, research/test_document_layout.py, research/test_editor_regressions_v186.py, research/test_contract_v188.py |

## Файлы и фотографии

| ID | Требование | Результат | Проверки |
| --- | --- | --- | --- |
| R115 | Материалы PDF/DOCX/PPTX проходят одинаковую серверную проверку содержимого, расширения и 25 МиБ; регистр расширения и общий MIME допустимы. | Проверено | research/test_files.py, research/test_assets_v16.py, research/test_storage_assets_v16.py, research/test_security_v16.py |
| R116 | Пустые/повреждённые файлы, ZIP, поддельные PDF, макросы, шифрование, опасные пути, ZIP-bomb и переименованные форматы отклоняются. | Проверено | research/test_files.py, research/test_assets_v16.py, research/test_storage_assets_v16.py, research/test_security_v16.py |
| R117 | Неудачная замена/откат не заменяет принятый файл; закрытый том не доступен через /media/. | Проверено | research/test_files.py, research/test_assets_v16.py, research/test_storage_assets_v16.py, research/test_security_v16.py |
| R118 | Скачивание имеет безопасное имя, проверенный Content-Type, attachment, nosniff, no-store; публичный маршрут выдаёт только текущую опубликованную версию. | Проверено | research/test_files.py, research/test_assets_v16.py, research/test_storage_assets_v16.py, research/test_security_v16.py |
| R119 | Несколько дополнительных материалов можно добавить подряд; после первого доступно «Добавить ещё». | Проверено | research/test_files.py, research/test_assets_v16.py, research/test_storage_assets_v16.py, research/test_security_v16.py |
| R120 | Удаление материала из новой версии не удаляет исторический файл; комментарий привязан к конкретному файлу. | Проверено | research/test_files.py, research/test_assets_v16.py, research/test_storage_assets_v16.py, research/test_security_v16.py |
| R121 | Фото карточки доступно ученику, назначенному модератору и куратору в пределах прав и располагается над названием/аннотацией. | Проверено | research/test_files.py, research/test_assets_v16.py, research/test_storage_assets_v16.py, research/test_security_v16.py |
| R122 | При разрешённых фотографиях фото 1200×675 обязательно перед публикацией; неверный размер отклоняется, автоматического кропа нет. | Проверено | research/test_files.py, research/test_assets_v16.py, research/test_storage_assets_v16.py, research/test_security_v16.py |
| R123 | Запрет фото скрывает сохранённые фотографии и закрывает прямой публичный URL; повторное разрешение возвращает их. | Проверено | research/test_files.py, research/test_assets_v16.py, research/test_storage_assets_v16.py, research/test_security_v16.py |
| R124 | Ошибки изображения/файла объясняются по-русски, не уничтожают текст; лимиты учитывают все загрузки запроса. | Проверено | research/test_files.py, research/test_assets_v16.py, research/test_storage_assets_v16.py, research/test_security_v16.py |

## Публичный сайт, лайки и дизайн

| ID | Требование | Результат | Проверки |
| --- | --- | --- | --- |
| R125 | Публичные списки, карточки, счётчики, фильтры и файлы применяют одно правило текущей публикации. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R126 | Поиск по названию, аннотации и ключевым словам не зависит от регистра и поддерживает русский/английский. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R127 | Фильтры по разделу, категории, теме, типу и году сочетаются, ошибки ввода не дают 500; пагинация сохраняет параметры. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R128 | Публичные URL не меняются при переименовании; после снятия возвращают 404 до восстановления. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R129 | Лайки и их число видны всем; гость получает предложение войти/зарегистрироваться. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R130 | Один лайк от авторизованного аккаунта; повторное нажатие снимает. Ученик, модератор, куратор и читатель могут ставить лайки. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R131 | Сортировка по лайкам действует до пагинации и во всех списках, по умолчанию по убыванию, доступно возрастание; равенство устойчиво. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R132 | Повторный клик/сбой сети/истёкшая сессия не создают неверный счётчик и показывают понятное действие. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R133 | Одна верхняя панель: слева логотип и название организации со ссылкой на главную, справа разделы и действия аккаунта у всех ролей. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R134 | Названия разделов центрированы; компьютерные кнопки одного размера и прокручиваются при избытке. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R135 | На мобильном остаётся Меню с прокруткой разделов в окне до пяти строк; аккаунт расположен вне прокручиваемого списка. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R136 | Вход, Мой профиль и Выйти — одинаковые жёлтые кнопки #FAC314; между профилем и выходом увеличен промежуток, разделитель убран. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R137 | Цветовая тема применяется ко всем элементам; Летово использует тёмно-синий, синий, официальный жёлтый, голубой и бордовый. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R138 | Нет подчёркиваний обычных ссылок, странных декоративных значков и технических пояснений MIT/метаданные в пользовательском потоке. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R139 | Под публичной работой есть подпись об авторских правах. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |
| R140 | Кнопки/формы/фильтры/таблицы и длинные русские строки выровнены и не выходят за границы ноутбука/телефона; возврат в кабинет доступен без прокрутки вверх. | Проверено | archive/tests.py, archive/test_theme_v182.py, research/test_likes_sort_v17.py, scripts/browser_likes_v17.py |

