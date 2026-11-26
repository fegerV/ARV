# V-Portal — карта API

Статус: аудит рабочего дерева 2026-11-26. Основной источник — `app/main.py`,
`app/api/routes/*.py`, `app/html/routes/*.py` и вызовы из `admin-frontend/src/**`.

Обозначения:

- **SPA** — endpoint реально используется Vue admin (`/admin-v2`).
- **Legacy** — endpoint/страница остаётся как rollback-контур.
- **Public** — без аутентификации, часто заморожен ради Android/QR.
- **SA** — только super admin.
- **Tenant** — результат ограничен `company_id` пользователя.
- **Placeholder** — серверная логика не реализована.

## 1. Базовые префиксы

- `/api/admin-v2/*` — новый слой агрегатов и admin-специфичных endpoint.
- `/api/*` — ресурсные REST API, общие с legacy и внешними клиентами.
- `/api/viewer/*` — контракт Android AR viewer, менять нельзя.
- `/api/public/*` — публичные ссылки для QR/viewer.
- `/admin/*`, `/companies`, `/projects`, `/ar-content/*`, `/settings`, `/backups`,
  `/analytics`, `/notifications`, `/storage`, `/admin/logs` — Jinja/htmx HTML.
- `/admin-v2`, `/admin-v2/{path:path}` — SPA shell, сам shell публичен, данные
  защищены через API.

## 2. Admin-v2 API

| Метод и путь | Назначение | Права / scope | Параметры и ответ | Статус |
|---|---|---|---|---|
| `GET /api/admin-v2/bootstrap` | сессия SPA | active user + Admin v2 canary | → `user`, `site`, `permissions`, `flags`, `available_modules` | SPA |
| `GET /api/admin-v2/dashboard` | агрегаты главной | active user, tenant; backup block SA | → `companies`, `projects`, `content`, `views{total,trend[14d]}`, `backup`, `recent_content` | SPA |
| `GET /api/admin-v2/analytics` | аналитика периода | active user, tenant | `days=7..365` → `summary`, `daily[days]`, `devices`, `browsers`, `device_models`, `companies`, `top_content` | SPA |
| `GET /api/admin-v2/options/companies` | bounded dropdown | tenant, `LIMIT 500` | → `{items:[{id,name,label,status}]}` | SPA |
| `GET /api/admin-v2/options/projects` | bounded dropdown | tenant + `company_id` | → `{items:[...]}` | SPA |
| `GET /api/admin-v2/search` | command palette | tenant, `q=2..80` | → `{query,companies[5],projects[5],content[8]}` | SPA |
| `GET /api/admin-v2/ar-content/{id}/rotation` | чтение rotation schedule | tenant, 404 при чужом ID | → `{content_id,schedule}` | SPA |
| `GET /api/admin-v2/settings` | все настройки | **SA** | секреты заменены `has_*` | SPA |
| `PUT /api/admin-v2/settings/{section}` | запись секции | **SA** | `general,security,storage,notifications,api,integrations,ar,backup` | SPA |

## 3. Ресурсные API, используемые SPA

### 3.1 Companies / Organizations

| Метод и путь | Права | Назначение |
|---|---|---|
| `GET /api/companies` | tenant | список, `page`, `page_size`, `search`, `status` |
| `GET /api/companies/{id}` | `require_company_access` | детали + `_links` + counts |
| `POST /api/companies` | **SA** | создание |
| `PUT /api/companies/{id}` | company access | обновление |
| `DELETE /api/companies/{id}` | **SA** | удаление, запрет при проектах |
| `GET|POST|DELETE /api/companies/{id}/yandex-*` | company access | Yandex Disk OAuth |

### 3.2 Projects

| Метод и путь | Права | Назначение |
|---|---|---|
| `GET /api/projects` | tenant | `page`, `page_size`, `company_id`, `search`, `status` |
| `GET|POST|PUT|DELETE /api/projects[/{id}]` | tenant | CRUD, плоские маршруты |
| `GET|POST|PUT|DELETE /api/companies/{id}/projects[/{pid}]` | company access | иерархические CRUD |
| `GET /api/projects/by-company/{id}` | tenant | legacy dropdown, дублируется admin-v2 options |

### 3.3 AR-объекты

| Метод и путь | Права | Назначение |
|---|---|---|
| `GET /api/ar-content` | tenant, fail-closed | список, whitelist `sort`, поиск, фильтры |
| `GET /api/ar-content/{id}` | tenant | `ARContentWithLinks`: `unique_id`, `public_url`, `qr_code_url`, `videos` |
| `POST /api/ar-content` | company access | создание + генерация QR/UID |
| `PUT /api/ar-content/{id}` | company access | общее обновление |
| `PATCH /api/companies/{cid}/projects/{pid}/ar-content/{id}/photo` | tenant + `content.manage` | замена фото/маркера; `require_company_access` |
| `PATCH .../video` | tenant + `content.manage` | замена видео; `require_company_access` |
| `DELETE /api/ar-content/{id}` | tenant | удаление + очистка storage |
| `GET /api/ar-content/{id}/marker/validate` | tenant | проверка маркера |
| `GET /api/ar-content/marker/{unique_id}`, `/image/{unique_id}`, `/by-unique/{unique_id}` | Public | публичные ссылки |
| `POST /api/ar-content/photo/analyze` | tenant | анализ изображения |

### 3.4 Видео, расписания, ротация

| Метод и путь | Права | Назначение |
|---|---|---|
| `GET /api/videos/ar-content/{id}/videos` | tenant | список видео + статусы + schedules |
| `POST /api/videos/ar-content/{id}/videos` | tenant | загрузка видео |
| `POST /api/videos/{id}/set-active` | tenant | выбирает `ARContent.active_video_id` |
| `POST /api/videos/{id}/active` | tenant | переключает `Video.is_active` |
| `PATCH /api/videos/ar-content/{id}/playback-mode` | tenant | `manual` → `active_video_id`; `sequential/cyclic` → `active_video_ids` |
| `GET|POST|PATCH|DELETE /api/videos/.../schedules[/{sid}]` | tenant | окна `video_schedules` |
| `POST /api/rotation/ar-content/{id}` | tenant | создание rotation schedule |
| `PUT|DELETE /api/rotation/{sid}` | tenant | обновление/удаление, whitelist полей |
| `POST /api/rotation/{sid}/sequence` | tenant | последовательность видео |
| `GET /api/rotation/ar-content/{id}/calendar?month=YYYY-MM` | tenant | календарь, источник выбора |

### 3.5 Прочее

| Домен | Endpoint | Права |
|---|---|---|
| Notifications | `/api/notifications`, `/mark-all-read`, `/mark-read`, `/{id}`, POST `''` | tenant/user scope; `/test*` — SA |
| Backups | `/api/backups/run`, `/history`, `/status`, `DELETE /{id}`, `/{id}/download` | все SA |
| Logs | `GET /api/admin/logs?lines=` | SA |
| Storage | `/api/storage/connections`, `/test`, `/stats`, `PUT /companies/{id}/storage` | чтение tenant/SA, запись SA |
| Storage signed URL | `GET /api/storage/yd-file?exp=&sig=` | HMAC вместо логина |
| Analytics | `/api/analytics/overview`, `/summary`, `/companies/{id}`, `/projects/{id}`, `/ar-content/{id}` | tenant |
| Analytics intake | `/api/analytics/ar-session`, `/mobile/sessions`, `/ar-diagnostic`, `/mobile/analytics` | Public, rate-limited |
| Auth | `/api/auth/login`, `/login-form`, `/logout`, `/me`, `/register` | register — SA |
| Health | `/api/health` public; `/status`, `/metrics` | SA |
| OAuth | `/api/oauth/authorize` SA; callback/folders | tenant/SA |
| AI | `/api/ai/process`, `/api/ai/jobs/{id}` | tenant; worker placeholder |

## 4. Legacy HTML (rollback)

| Маршрут | Назначение | Особые правила |
|---|---|---|
| `GET /admin` | dashboard | tenant scope |
| `/companies`, `/companies/create`, `/companies/{id}` | организации | create/delete SA |
| `/projects`, `/projects/create`, `/projects/{id}` | проекты | tenant scope |
| `/ar-content`, `/ar-content/create`, `/ar-content/{id}` | AR-объекты | tenant scope |
| `POST /ar-content/{id}/copy-link`, `GET /qr-code`, `DELETE`, `PUT /restore` | htmx-фрагменты | только legacy |
| `/analytics` | аналитика | tenant scope, `period` whitelist |
| `/notifications`, `/notifications/{id}` | уведомления | tenant/user scope |
| `/storage`, `/storage/test` | хранилища | SA branch |
| `/settings`, `/settings/{section}` | настройки | SA |
| `/backups` | backups | SA |
| `/admin/logs` | логи | SA |
| `/help` | справка | открыта всем активным; оперативная часть только SA |

## 5. Замороженный публичный контракт

| Endpoint | Назначение | Почему нельзя менять |
|---|---|---|
| `GET /view/{unique_id}` | QR landing | все выпущенные QR ведут сюда |
| `GET /ar/{unique_id}` | legacy redirect | старые QR |
| `GET /.well-known/assetlinks.json` | Android App Links | validation |
| `GET /api/public/ar/{unique_id}/content` | публичные данные | viewer fallback |
| `GET /api/viewer/ar/{unique_id}/manifest` | манифест Android | `manifest_version = "1"`, JSON keys, Redis cache; admin-мутации сбрасывают `manifest:{unique_id}` |
| `GET /api/viewer/ar/{unique_id}/active-video` | текущее видео | Android playback |
| `GET /api/viewer/ar/{unique_id}/check` | проверка доступности | Android |

## 6. Известные дефекты контракта

1. `GET /api/analytics/company/{id}` вызывает `analytics_company(company_id, db)`
   без обязательных аргументов → ожидаемый 500. Не использовать в V-Portal.
2. `GET /api/public/ar/{unique_id}/content` ссылается на несуществующие поля
   `ARContent.name/image_url/preview_url` — legacy/broken.
3. `POST /api/ai/process` создаёт реальную запись `AIJob`, но воркер — placeholder
   с имитацией прогресса. Не показывать как рабочую генерацию.
4. `GET /api/analytics/overview.revenue` всегда `0.0`; это не финансовый отчёт.
5. Исправлено 2026-11-26: `PATCH .../ar-content/{id}/photo` и `/video`
   проверяют tenant-доступ и `content.manage`; regression покрыт тестами.
6. В `docs/IDOR_BOLA_AUDIT.md` часть статусов устарела; актуальный источник —
   `SECURITY_AUDIT_REPORT.md` и код.

## 7. Правила расширения API

- Новый admin-агрегат → `/api/admin-v2/*`, не раздувать ресурсные роуты.
- Любой новый список получает `page`, `page_size`, фильтры и whitelist sort.
- Ответ всегда ограничен tenant на Backend, даже если UI скрыл кнопку.
- Изменение статуса/владения/оплаты — транзакция + аудит, не прямой PATCH баланса.
- Feature flag проверяется на Backend до выполнения мутации.
- Публичные viewer-контракты меняются только через версионирование манифеста.

## 8. Карточка модуля «API map»

| Поле | Значение |
|---|---|
| Текущее состояние | 9 admin-v2 endpoint, обширные ресурсные API, legacy HTML дублирует часть функционала |
| Существующие API | см. разделы 2–5 |
| Необходимые изменения | simulator endpoint, ownership/order/billing API; flags, permission codes и cache invalidation реализованы 2026-11-26 |
| Зависимости | RBAC, модели данных, scheduler, storage |
| Приоритет | P0 для исправления gaps; P1 для новых доменов |
| Риски | использование broken alias, рассинхрон SPA и legacy, утечка tenant-данных |
| Критерии приёмки | каждый UI-экран имеет задокументированный API; нет вызовов placeholder; исключения перечислены |
| Тестовые сценарии | контрактные тесты, 401/403, tenant isolation, smoke на ключевые маршруты |

## 9. Тестовые сценарии

1. Для каждого экрана SPA перехватить сетевые вызовы и сравнить со списком раздела 2–3.
2. Guest → 401 на всех `/api/admin-v2/*`.
3. Tenant A → 403/404 на ресурсы tenant B.
4. SA → доступ к settings/backups/logs/health.
5. `/api/analytics/company/{id}` не используется в UI; отдельный regression test
   должен подтвердить исправление 500.
6. Public viewer manifest остаётся совместимым с Android JSON-схемой.
