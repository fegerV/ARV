# V-Portal — роли, права и изоляция данных

Статус: аудит рабочего дерева 2026-11-26. Источники: `app/models/user.py`,
`app/api/deps_authz.py`, `app/api/routes/auth.py`, `app/html/utils.py`,
`app/middleware/csrf.py`, `tests/test_idor_security.py`,
`docs/SECURITY_AUDIT_REPORT.md`.

## 1. Фактическая модель

`User` содержит:

- `role` — строка с DB check `admin | editor | user`;
- `is_super_admin: bool`;
- `company_id: int | null`;
- `is_active: bool`;
- `login_attempts`, `locked_until`.

С 2026-11-26 поле `role` участвует в авторизации Admin v2 и его ресурсных
mutation endpoint через централизованные `ROLE_PERMISSIONS` и
`require_permission(...)`. `is_super_admin` по-прежнему даёт `*`, а
`company_id` независимо ограничивает tenant scope. Неизвестная роль fail-closed.

Уровни проверки:

1. `get_current_active_user` — аутентификация и `is_active`.
2. `require_super_admin` — глобальные операции.
3. `require_company_access` / `require_resource_access` —tenant-доступ.
4. Императивные проверки внутри handler — для flat-ID endpoint и HTML pages.
5. `false()` fail-closed, если у не-super пользователя нет `company_id`.

## 2. Текущая матрица enforcement

| Группа | Super admin | Пользователь компании | Без компании |
|---|---|---|---|
| `/api/admin-v2/bootstrap` | да | да | да |
| `/api/admin-v2/dashboard`, `/analytics`, `/search`, `/options/*` | все данные | только свой tenant | пусто/fail-closed |
| `/api/admin-v2/settings` GET/PUT | да | 403 | 403 |
| `/api/backups/*` | да | 403 | 403 |
| `/api/admin/logs`, `/api/health/status`, `/metrics` | да | 403 | 403 |
| `POST/DELETE /api/companies` | да | 403 | 403 |
| `POST /api/auth/register` | да | 403 | 403 |
| CRUD компаний/проектов/AR/videos/rotation | да | только свой tenant | 403/404 |
| `/api/storage/connections` | запись — да | чтение своего/default | 403 |
| `/api/storage/yd-file` | HMAC-подпись | HMAC-подпись | HMAC-подпись |
| HTML `/settings`, `/backups`, `/admin/logs` | да | 403 | redirect/403 |
| HTML `/admin`, `/companies`, `/projects`, `/ar-content`, `/analytics` | да | page доступна, данные ограничены | redirect на login/403 |

## 3. Роли из требований V-Portal

| Роль | Статус в Backend | Текущее представление | Целевые permission codes |
|---|---|---|---|
| Суперадминистратор | реализовано | `is_super_admin=True` | `*` |
| Администратор организации | реализовано для текущих модулей | `role=admin` + `company_id` | `organization.manage`, `project.manage`, `content.manage`, `video.manage`, `schedule.manage` |
| Редактор | реализовано для текущих модулей | `role=editor` + `company_id` | `project.manage`, `content.manage`, `video.manage`, `schedule.manage` |
| Наблюдатель | реализовано для текущих модулей | `role=user` + `company_id` | read-only: company/project/content/analytics/notifications/storage |
| Художник | не реализовано | нет отдельной роли | `template.read`, `ai.generate`, `asset.upload` |
| Оператор AI-генераций | не реализовано | нет | `ai.queue.manage`, `ai.retry`, `ai.moderate` |
| Финансовый менеджер | не реализовано | нет | `finance.read`, `billing.refund`, `billing.manage` |
| Аналитик | не реализовано | нет | `analytics.read`, `analytics.export` |
| Владелец AR-объекта | не реализовано | данные владельца хранятся на `ARContent` | `content.own`, `content.share` |

Вывод: внедрение RBAC требует миграции модели пользователя и backend-зависимостей.
Frontend-матрица сама по себе безопасность не обеспечит.

## 4. Известные проблемы

### 4.1 PATCH photo/video: tenant-gap закрыт 2026-11-26

`app/api/routes/ar_content.py`:

- `PATCH /api/companies/{company_id}/projects/{project_id}/ar-content/{content_id}/photo`
- `PATCH .../video`

теперь используют `require_company_access` вместе с `content.manage`. Попытка
заменить media другого tenant отклоняется до изменения файла. Наличие обеих
dependencies зафиксировано regression-тестом в `tests/test_idor_security.py`.

### 4.2 HTML-страницы доступны всем активным пользователям

`require_active_user` проверяет только вход. Каждый handler обязан сам ограничивать
свои запросы через `require_company_scope` / `require_super_admin`. Исторически
здесь уже были IDOR (ARV-031…038), включая GET-страницы и dashboard aggregates.

### 4.3 UI раскрывает привилегированный функционал

`templates/components/sidebar.html` показывает ссылки Settings/Backups/Logs всем
аутентифицированным пользователям. Handler возвращают 403, но пункты меню следует
скрывать. В Vue admin `meta.superAdmin` уже скрывает эти маршруты.

### 4.4 Устаревшие отчёты

`docs/IDOR_BOLA_AUDIT.md` описывает состояние до исправлений. Актуальный источник —
`docs/SECURITY_AUDIT_REPORT.md` и код. Часть формулировок про `/api/backups/*`
неточна: проверка прав была, но использовалась неверная колонка
`backup_history.company_id` (владелец Yandex Disk, а не владелец данных).

## 5. Целевая модель RBAC

### 5.1 Backend

1. Ввести `Permission` как код (`content.edit`, `finance.read`, ...).
2. Связать роли с правами через таблицы `roles`, `permissions`, `role_permissions`,
   `user_roles` или расширить существующую модель — решение после миграции.
3. Заменить разрозненные `role == "..."` на dependency:
   `require_permission("content.edit")` + `require_company_scope`.
4. Super admin сохраняет полный доступ, но критические действия (payment/refund,
   AI provider keys, backup restore) получают отдельный audit trail.
5. Публичный QR остаётся read-only: никаких mutation endpoint по `unique_id`.

### 5.2 Frontend

- `bootstrap` возвращает `permissions`, `flags`, `available_modules`.
- `PermissionGate` и `FlagGate` — единственные компоненты проверки в UI.
- Route guard проверяет `meta.permission` и `meta.flag`.
- Кнопка без permission не рендерится; прямой вызов API всё равно вернёт 403.

## 6. CSRF и сессия

--token живёт в HttpOnly cookie `access_token`; SPA не читает его из JS.
- CSRF middleware проверяет только mutating методы при наличии cookie.
- Исключения — ровно четыре pre-auth path: `/api/auth/login`,
  `/api/auth/login-form`, `/admin/login-form`, `/admin/login-2fa`.
- Prefix/substring-совпадения запрещены (исторический ARV-030).
- `api.ts` и `upload()` передают `X-CSRF-Token` из cookie `csrf_token`.
- Bearer-only client CSRF не использует — это отдельный контракт.

## 7. Карточка модуля «RBAC»

| Поле | Значение |
|---|---|
| Текущее состояние | super_admin + tenant scope + permission map для `admin/editor/user`; HTML handlers остаются дополнительной поверхностью |
| Существующие API | bootstrap, deps_authz, auth register/login/logout, require_super_admin |
| Необходимые изменения | DB-backed custom roles для будущих доменов, audit trail критических операций, выравнивание legacy sidebar |
| Зависимости | миграции БД, тестовая матрица, feature flags |
| Приоритет | P0 — до добавления clients/orders/finance |
| Риски | cross-tenant доступ, ложное чувство защиты от UI-hidden кнопок, breaking legacy |
| Критерии приёмки | каждая защищённая операция имеет backend permission; 10 ролей описаны; no-company fail-closed; legacy admin работает |
| Тестовые сценарии | role matrix, cross-tenant IDOR, CSRF, HTML page parity |

## 8. Тестовые сценарии

1. Для каждого endpoint из `ADMIN-API-MAP.md` вызвать с super admin, tenant A,
   tenant B, без компании и ожидаемо получить 200/403/404.
2. Tenant A пытается заменить фото/видео tenant B → 403, файл не изменён.
3. Пользователь без компании видит пустые списки, а не данные всех компаний.
4. Прямой переход на `/backups`, `/logs`, `/settings` в legacy → 403.
5. Mutating fetch без `X-CSRF-Token` → 403; с корректным → 200.
6. Похожие на исключения пути (`/api/auth/login-evil`) не обходят CSRF.
7. Публичный QR/viewer не принимает mutation и не:set ownership.
