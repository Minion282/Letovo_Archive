# Карта маршрутов V1.6

Маршруты соответствуют `config/urls.py` и приложениям. `pk` работы/версии/изображения — UUID, пользователя и классификации — integer. Изменения требуют CSRF и соответствующих прав. Активный раздел и участие проверяются сервером; ID из формы не даёт доступа сам по себе.

## Публичная часть

| URL | Имя | Поведение |
| --- | --- | --- |
| `/` | `archive:home` | GET; первый запуск, ожидание либо организация с карточками разделов |
| `/health/` | `health` | Минимальная проверка работоспособности |
| `/about/` | `archive:about` | GET; 301 на главную |
| `/branding/logo/` | `archive:logo` | GET проверенного текущего логотипа |
| `/divisions/<int:pk>/` | `archive:division_detail` | GET неудалённого раздела, категорий и публикаций |
| `/catalog/` | `archive:catalog` | GET; `q,division,section,topic,kind,year,page` |
| `/catalog/topics/` | `archive:catalog_topics` | GET допустимых публичных тем выбранной категории |
| `/research/public/<uuid:pk>/` | `research:public_detail` | GET текущего публичного снимка текста и метаданных |
| `/research/public/<uuid:pk>/download/` | `research:public_download` | GET основного файла при наличии |

`section` — историческое имя параметра категории; `category` поддерживается как совместимый вариант. `year` — год самой работы, `kind=RESEARCH|MATERIAL`. Поиск до 200 символов, по 12 результатов на страницу. Все публичные списки и материалы используют одно правило публикации и неудалённой цепочки классификации.

## Аккаунты и участия

| URL | Имя | Поведение |
| --- | --- | --- |
| `/accounts/setup/` | `accounts:curator_register` | GET/POST только до исходного куратора; затем 404 |
| `/accounts/register/` | `accounts:register_choice` | GET выбор роли при разрешённой регистрации |
| `/accounts/register/student/`, `/accounts/register/moderator/` | `accounts:register` | GET/POST; код нужного раздела |
| `/accounts/login/` | `accounts:login` | GET/POST единый вход |
| `/accounts/logout/` | `accounts:logout` | POST выход |
| `/accounts/password/` | `accounts:password_change` | GET/POST собственный пароль |
| `/accounts/profile/` | `accounts:profile` | GET/POST собственные данные; email требует текущий пароль |
| `/accounts/divisions/` | `accounts:choose_division` | GET/POST выбор доступного раздела |
| `/accounts/divisions/join/` | `accounts:join_division` | GET/POST присоединение существующего аккаунта по коду |
| `/accounts/dashboard/` | `accounts:dashboard` | GET нужный кабинет/выбор/статус заявки |
| `/accounts/users/` | `accounts:users` | GET куратор; поиск и одно представление, участие по разделам |
| `/accounts/users/<int:pk>/` | `accounts:user_detail` | GET куратор, карточка и участия |
| `/accounts/users/<int:pk>/application/` | `accounts:application` | POST куратор, решение в указанном разделе |
| `/accounts/users/<int:pk>/assignment/` | `accounts:assignment` | POST куратор, назначение в указанном разделе |
| `/accounts/users/<int:pk>/active/confirm/` | `accounts:active_confirmation` | GET подтверждение без изменения данных |
| `/accounts/users/<int:pk>/active/` | `accounts:toggle_active` | POST куратор, активность всего аккаунта |

## Организация и классификация

| URL | Имя | Поведение |
| --- | --- | --- |
| `/manage/settings/` | `archive:settings` | GET выбор настроек; незавершённая настройка ведёт к организации |
| `/manage/settings/organization/` | `archive:organization_settings` | GET/POST куратор, общие настройки и логотип |
| `/manage/settings/divisions/` | `archive:division_settings` | GET куратор, список разделов |
| `/manage/settings/divisions/new/` | `archive:division_create` | GET/POST куратор, создание до лимита пяти |
| `/manage/settings/divisions/<int:pk>/` | `archive:division_edit` | GET/POST куратор, изменение раздела |
| `/manage/settings/divisions/<int:pk>/code/` | `archive:division_rotate_code` | POST новый код раздела, один показ |
| `/manage/settings/divisions/<int:pk>/reorder/` | `archive:division_reorder` | POST перемещение раздела |
| `/manage/settings/divisions/<int:pk>/delete/` | `archive:division_delete` | GET подтверждение, POST логическое удаление |
| `/manage/classification/` | `archive:classification` | GET выбор раздела, затем `?division=<id>` |
| `/manage/classification/section/new/` | `archive:section_create` | GET/POST категория в выбранном разделе |
| `/manage/classification/section/<int:pk>/` | `archive:section_edit` | GET/POST изменение категории |
| `/manage/classification/section/<int:pk>/delete/` | `archive:section_delete` | GET подтверждение, POST логическое удаление |
| `/manage/classification/section/<int:pk>/reorder/` | `archive:section_reorder` | POST внутри раздела |
| `/manage/classification/section/<int:pk>/topics/` | `archive:bulk_topics` | GET/POST список `Название | Описание` |
| `/manage/classification/topic/new/` | `archive:topic_create` | GET/POST новая тема |
| `/manage/classification/topic/<int:pk>/` | `archive:topic_edit` | GET/POST изменение темы |
| `/manage/classification/topic/<int:pk>/delete/` | `archive:topic_delete` | GET подтверждение, POST логическое удаление |
| `/manage/classification/topic/<int:pk>/reorder/` | `archive:topic_reorder` | POST внутри категории |

Старый `/manage/settings/code/` сохранён как маршрут совместимости. Для обычной работы используйте код выбранного раздела из его настроек.

## Работы, изображения и восстановление

| URL | Имя | Поведение |
| --- | --- | --- |
| `/research/` | `research:index` | GET кабинет выбранного раздела; `view`, `q`; допустимые старые `status` |
| `/research/new/` | `research:new` | GET/POST ученик/куратор, новый черновик |
| `/research/new/prepare/` | `research:prepare_document` | POST прозрачная идемпотентная подготовка закрытого черновика автора |
| `/research/<uuid:pk>/autosave/` | `research:autosave` | POST текст/замечания/метаданные, ожидаемая ревизия, без нового файла |
| `/research/topics/` | `research:topics` | GET доступных тем своей категории |
| `/research/<uuid:pk>/` | `research:detail` | GET доступная закрытая карточка и история |
| `/research/<uuid:pk>/edit/` | `research:edit` | GET/POST владелец редактируемой работы |
| `/research/<uuid:pk>/submit/` | `research:submit` | GET подтверждение, POST отправка/прямая публикация |
| `/research/<uuid:pk>/recall/` | `research:recall` | GET подтверждение, POST автор-ученик до решения |
| `/research/<uuid:pk>/decision/` | `research:decision` | GET/POST назначенный здесь модератор текущего снимка |
| `/research/<uuid:pk>/visibility/` | `research:visibility` | GET подтверждение, POST куратор снятие/восстановление публикации |
| `/research/<uuid:pk>/versions/<uuid:version_pk>/download/` | `research:version_download` | GET основного файла точной закрытой версии |
| `/research/<uuid:pk>/draft/download/` | `research:draft_download` | GET владелец/куратор |
| `/research/<uuid:pk>/images/` | `research:upload_image` | POST изображения в редактируемую работу |
| `/research/<uuid:pk>/images/<uuid:image_pk>/` | `research:document_image` | GET; гостю только из текущего публичного снимка, иначе проверка закрытого доступа |
| `/research/<uuid:pk>/versions/<uuid:version_pk>/restore-review/` | `research:restore_review` | GET подтверждение, POST текст/замечания в доработку с проверкой ревизии |
| `/research/notifications/` | `research:notifications` | GET только свои уведомления |
| `/research/notifications/read/<int:pk>/` | `research:notification_read` | POST только своё уведомление |

Прямого `/media/` нет. GET не выполняет отправку, решение, отзыв, удаление, восстановление, назначение или смену кода. UUID не отменяет проверки участия и состояния.

## Дополнения V1.6

- Проверка классификации регистрации: `/accounts/registration-plan/`, POST с обычным CSRF и действующим кодом.
- Коды разделов доступны куратору через ссылку «Посмотреть код» в настройках; ответ не кешируется.
- Маршруты загрузки/выдачи дополнительных материалов и фото перечислены в `research/urls.py`; они проверяют принадлежность работе и опубликованную версию.
- `/about/` возвращает постоянное перенаправление на `/`, а не отдельный раздел.
