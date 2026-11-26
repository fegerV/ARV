# V-Portal — продуктовая дорожная карта

Статус: проект на основе аудита рабочего дерева 2026-11-26. Документ описывает
последовательность изменений, не разрешает включать неподтверждённый функционал
и не меняет rollback-стратегию.

Главная концепция: **один физический объект — множество цифровых историй.
Картина, история которой никогда не заканчивается.**

## 1. Неизменяемые ограничения

- Android-приложения продолжают работать: `/api/viewer/*`, схема манифеста,
  `manifest_version = "1"`, deep link `arv://view/{id}`.
- Все выпущенные QR-коды продолжают вести на `/view/{unique_id}`.
- Backend переписывается только при обоснованной необходимости.
- Legacy `/admin` остаётся доступным до отдельного релиза приёмки.
- Изоляция данных между организациями обеспечивается Backend.
- Feature flags включают только реально существующие серверные функции.

## 2. Приоритеты

| Приоритет | Смысл |
|---|---|
| P0 | блокирует безопасность или текущую приёмку админки |
| P1 | следующий шаг после переноса рабочего функционала |
| P2 | расширение платформы, зависит от P0/P1 |
| P3 | долгосрочные инициативы |

## 3. Сводка модулей

| Модуль | Состояние | Приоритет | Следующий шаг |
|---|---|---|---|
| Platform / shell | частично готово | P0 | единая навигация, flags, breadcrumbs, error boundary |
| Dashboard | готово | P0 | расширить виджеты только реальными данными |
| AR-объекты | готово | P0 | облачные загрузки и durable jobs |
| Видеотека | частично | P1 | отдельный список с фильтрами и защитой от удаления |
| Календарь | частично | P1 | event API и server-side simulator |
| Ротация | частично | P0 | точный simulator; manifest cache уже сбрасывается |
| Проекты | готово | P1 | несколько AR-объектов и маркеров на проект |
| Организации | готово | P0 | ролевая матрица и tenant UI |
| Клиенты | не реализовано | P1 | Customer/Owner модели и безопасная активация |
| Заказы | не реализовано | P2 | Order state machine и pricing API |
| AI-генерации | placeholder | P2 | durable queue и provider adapters |
| Шаблоны историй | не реализовано | P2 | template model/versioning |
| Финансы | не реализовано | P2 | Ledger, reservations, webhooks, refunds |
| Аналитика | готово базово | P1 | точные определения метрик и расширенные отчёты |
| Интеграции | частично | P1 | server-side integration registry |
| Хранилища | готово | P0 | storage health в dashboard, quota |
| Система | готово | P0 | RBAC, audit log, health/metrics visibility |

## 4. Этапы

### Этап 1 — аудит

**Результат:** подготовлена документация:

- `ADMIN-ARCHITECTURE.md`
- `ADMIN-NAVIGATION.md`
- `ADMIN-DESIGN-SYSTEM.md`
- `ADMIN-API-MAP.md`
- `ADMIN-RBAC.md`
- `VIDEO-SCHEDULING.md`
- `CUSTOMER-OWNERSHIP.md`
- `AI-GENERATION-ARCHITECTURE.md`
- `BILLING-ARCHITECTURE.md`
- `PRODUCT-ROADMAP.md`

Все документы содержат текущее состояние, API, изменения, зависимости,
приоритет, риски, критерии приёмки и тестовые сценарии.

### Этап 2 — базовая архитектура

1. backend-driven `permissions/flags` в `/api/admin-v2/bootstrap`;
2. единый `navigation.ts` для sidebar, palette и breadcrumbs;
3. `PermissionGate`, `FlagGate`, centralized error boundary;
4. brand token `#00A800` с проверкой контраста;
5. role matrix tests и failure-path acceptance.

**Выход:** все 16 разделов имеют понятный статус и видимость, но будущие модули
не притворяются рабочими.

### Этап 3 — перенос рабочего функционала

Уже перенесено: dashboard, AR-объекты, видео внутри detail, проекты,
организации, хранилища, ротация, расписания, настройки, аналитика, уведомления,
backups, logs.

Осталось:

- отдельная видеотека с card/table modes;
- resumable/object-storage uploads;
- durable background jobs;
- проверка failure paths 401/403/422/500/offline/timeout;
- Playwright вместо или вместе с CDP smoke;
- canary flag и telemetry comparison.

### Этап 4 — улучшение управления контентом

1. calendar events API и representations day/week/month/list;
2. server-side playback simulator;
3. conflict warnings;
4. history of changes;
5. diagnostics: recognition quality only if telemetry exists.

Manifest cache invalidation закрыта 2026-11-26 и не блокирует этап 4.

### Этап 5 — подготовка будущих модулей

Порядок зависимостей:

```text
RBAC → Customer/Ownership → Templates → Orders → Billing → AI → Finance reports
```

Клиенты, заказы, AI и финансы не должны блокировать завершение переноса
текущего функционала. Каждый модуль подключается отдельным feature flag.

## 5. Карточки приёмки по этапам

| Этап | Критерии приёмки | Тестовые сценарии |
|---|---|---|
| 1. Аудит | 10 документов созданы; нет вымышленных API; legacy контракты перечислены | cross-check docs и кода |
| 2. База | flags/permissions с Backend; навигация едина; 401/403/500 обработаны | role matrix, flag off, deep links |
| 3. Перенос | все рабочие legacy-сценарии повторены в SPA; `/admin` работает | Playwright + smoke, parity checklist |
| 4. Контент | simulator совпадает с playback; кэш сбрасывается; конфликты видны | date rule, schedule, cycle, cache purge |
| 5. Модули | каждый модуль имеет API, RBAC и audit до включения флага | order lifecycle, billing idempotency, AI moderation |

## 6. Риски верхнего уровня

| Риск | Митигация |
|---|---|
| Преждевременный cutover `/admin` | отдельный unchecked пункт в `ADMIN_V2_PLAN.md`, canary flag |
| Cross-tenant доступ | Backend scope + role matrix tests + no-company fail-closed |
| Расхождение календаря и playback | simulator на серверной логике, реальные тесты правил |
| Старый Android/QR сломается | frozen contract tests, версионирование манифеста |
| Фиктивные функции | feature flags и явные статусы «не реализовано» |
| Утечка PII/биометрии | не собирать кадры камеры в обычную аналитику; tenant scope |
| Финансовые ошибки | ledger, idempotency, server-side pricing, refunds |

## 7. Метрики готовности релиза

- `vue-tsc`, `npm run build`, `npm run test`, backend targeted suite — зелёные.
- CDP/Playwright smoke: desktop 1440 px и mobile 390 px, без console/network errors.
- Role matrix: super admin, tenant admin, editor/user, no-company.
- Failure paths: 401, 403, 422, 500, offline, upload timeout.
- Public viewer manifest: совместим с Android, QR и deep links работают.
- `/admin` доступен; redirect не включён.

## 8. Карточка модуля «Дорожная карта»

| Поле | Значение |
|---|---|
| Текущее состояние | аудит завершён; список модулей и приоритетов согласован с кодом |
| Существующие API | см. `ADMIN-API-MAP.md`; roadmap не добавляет новых контрактов |
| Необходимые изменения | scheduler simulator, Customer/Order/AI/Billing модели; flags, RBAC, cache invalidation и failure-path acceptance закрыты 2026-11-26 |
| Зависимости | все десять документов; Playwright matrix и telemetry-сравнение до cutover |
| Приоритет | P0 для базы; P1–P3 для расширений |
| Риски | преждевременный cutover, фиктивные модули, cross-tenant доступ |
| Критерии приёмки | каждый модуль имеет владельца, статус, API и тесты до включения флага |
| Тестовые сценарии | role matrix, flag off, simulator parity, billing idempotency, public QR regression |

## 9. Ссылки на документы

| Документ | Тема |
|---|---|
| `ADMIN-ARCHITECTURE.md` | слои, модули, state, flags, совместимость |
| `ADMIN-NAVIGATION.md` | 16 разделов, маршруты, visibility |
| `ADMIN-DESIGN-SYSTEM.md` | токены, компоненты, доступность |
| `ADMIN-API-MAP.md` | все API, legacy/public контракты, gaps |
| `ADMIN-RBAC.md` | роли, permissions,tenant isolation |
| `VIDEO-SCHEDULING.md` | правила выбора видео, календарь, simulator |
| `CUSTOMER-OWNERSHIP.md` | клиенты, владелец, безопасная активация |
| `AI-GENERATION-ARCHITECTURE.md` | задачи, провайдеры, очередь, модерация |
| `BILLING-ARCHITECTURE.md` | ledger, резервы, платежи, возвраты |
| `ADMIN_V2_PLAN.md` | текущий план переноса и acceptance checklist |
