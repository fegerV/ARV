# V-Portal — архитектура административного интерфейса

Документ фиксирует фактическое состояние админ-панели на дату аудита и целевую
модульную архитектуру. Он не является планом немедленной замены Backend и не
разрешает включать вымышленные функции в интерфейс.

Статус: **проект архитектуры, основан на аудите рабочего дерева 2026-11-26**.
Связанные документы: `ADMIN_V2_PLAN.md`, `ADMIN-API-MAP.md`, `ADMIN-NAVIGATION.md`,
`ADMIN-RBAC.md`, `VIDEO-SCHEDULING.md`, `PRODUCT-ROADMAP.md`.

## 1. Цели и ограничения

1. Развивать существующий Vue 3 SPA в `admin-frontend/` как V-Portal, не переписывая
   работающий FastAPI Backend без обоснованной необходимости.
2. Сохранить `/admin` (Jinja + htmx) как рабочий rollback-контур до завершения
   приёмки. Перенаправление `/admin → /admin-v2` не выполнять.
3. Не нарушать Android-приложение и уже выпущенные QR-коды:
   `/view/{unique_id}`, `/ar/{unique_id}`, `arv://view/{id}`, схему манифеста
   `manifest_version = "1"` и контракт `/api/viewer/*` считать замороженными.
4. Использовать только реально существующие API. Для отсутствующих возможностей
   интерфейс показывает «недоступно/скоро» или скрывается feature flag, но не
   создаёт локальные муляжи данных.
5. Изоляция арендаторов обеспечивается Backend. Frontend лишь повторяет
   визуальные ограничения и не является границей безопасности.
6. Новые модули подключаются постепенно, через backend-управляемые feature flags
   и route guards, без блокировки переноса уже работающего функционала.

## 2. Фактическое состояние

| Слой | Что есть сейчас | комментарий |
|---|---|---|
| Backend | FastAPI, SQLAlchemy async, PostgreSQL в проде | Основные API в `app/api/routes/*`, HTML/htmx в `app/html/routes/*` |
| Новый UI | Vue 3 + TypeScript + Vite SPA в `admin-frontend/` | сборка в `static/admin-v2/`, вход `/admin-v2` |
| Legacy UI | Jinja-шаблоны, htmx, Alpine | остаётся на `/admin`, `/companies`, `/projects`, `/ar-content`, `/settings`, `/backups`, `/analytics` и т. д. |
| Session | HttpOnly-cookie `access_token`, `/api/admin-v2/bootstrap`, CSRF-header | SPA не читает токен из JS |
| Server state | `@tanstack/vue-query`, query keys, invalidation, polling | глобальный `staleTime` 30 с, retry только 5xx |
| Client state | Pinia `stores/session.ts` | пользователь, тема, сайдбар; доменных сторов нет |
| Lists | `useListState` | debounce 300 мс, server pagination, URL sync, page size 20/50/100 |
| Feedback | `useFeedback` + toasts + confirm dialog | `window.confirm` не используется |
| Navigation | `AppShell`, `CommandPalette`, router | 14 lazy-route, один `beforeEach`, `meta.module` / `meta.permission` / `meta.superAdmin` |
| Design | CSS-токены, light/dark, breakpoints 1100/820/560 | внешней UI-библиотеки нет; иконки `@lucide/vue` |
| Tests | `vue-tsc`, Vite build, Vitest 5 тестов, CDP smoke | component-тестов пока нет |

Точный стек из `admin-frontend/package.json`: Vue `^3.5.0`, vue-router `^4.6.0`,
Pinia `^3.0.0`, `@tanstack/vue-query` `^5.90.0`, `@lucide/vue` `^1.80.0`,
Vite `^7.2.0`, TypeScript `~5.9.0`, `vue-tsc` `^3.1.0`, Vitest `~3.2.7`.
Стек менять без причины нет; новые решения должны вписываться в него.

## 3. Принципы проектирования

### 3.1 Backend — единственный источник истины

- Любой экран V-Portal получает данные через типизированный `api<T>()` из
  `src/lib/api.ts`. Прямого доступа к БД или локальных «демо-данных» нет.
- Агрегаты для главной и аналитики живут на Backend (`/api/admin-v2/dashboard`,
  `/api/admin-v2/analytics`), а не вычисляются из нескольких UI-запросов.
- Симулятор воспроизведения и календарь должны вызывать серверную логику
  выбора видео. Отдельный алгоритм на Vue запрещён.
- Финансовые операции, смена владельца, генерация и публикация контента
  остаются серверными транзакциями.

### 3.2 Модульность по бизнес-доменам

Сейчас модули организованы по типам файлов (`views/`, `components/`, `composables/`).
Цель — постепенно перейти к доменным папкам, не ломая существующие импорты:

```text
src/
  app/                  # bootstrap, router, shell, error boundary
  shared/               # UI-кит, tokens, format, api client, feedback
  domains/
    dashboard/
    ar-content/
    video-library/
    calendar/
    rotation/
    projects/
    organizations/
    clients/
    orders/
    ai-generations/
    story-templates/
    finance/
    analytics/
    integrations/
    storage/
    system/
```

Каждый домен содержит только те файлы, которые ему действительно нужны:

```text
domain/
  api.ts          # типизированные вызовы, query keys
  types.ts        # контракты из Backend
  queries.ts      # useQuery/useMutation, invalidation
  components/
  views/
  routes.ts       # ленивые route records + meta.flag/meta.permission
```

Порядок миграции: сначала создаётся домен с типами и API, затем перевод одного
существующего view, затем удаление старого файла. Один PR — один домен.

### 3.3 Состояние и данные

- Server state: TanStack Query. Query key включает все параметры фильтра/страницы.
- UI state: локальные `ref` внутри view или доменный composable, если состояние
  используется более чем одним компонентом.
- Глобальный UI state: Pinia только для сессии, темы, сайдбара и, в будущем,
  уведомлений/feature flags.
- Списки: `useListState` — единственная точка для debounce, пагинации и URL sync.
- Изменения: оптимистичные обновления допустимы только для безопасных операций
  (mark-read, пользовательские настройки). Для медиа, ротации и прав — refetch
  с сервера после мутации.

### 3.4 Ошибки и наблюдаемость

- Единый `ApiError` уже разбирает `detail` FastAPI. Добавить centroлizado error
  boundary в `App.vue`, чтобы 401/403/422/500 не приводили к пустому экрану.
- 401: re-bootstrap → при подтверждении redirect на `/admin/login?next=...`.
- 403: понятная страница «нет доступа» + возврат на безопасный маршрут.
- 422: показывать полевые ошибки формы, не общий toast.
- 5xx/offline: retry с Lag/backoff и сохранение введённых значений формы.

## 4. Авторизация и feature flags

Текущая проверка: `router.beforeEach` загружает сессию, при 401 уходит на legacy
login, а `meta.superAdmin` молча перенаправляет не-администратора на dashboard.
Этого недостаточно для 16 разделов и будущих ролей.

Целевая модель:

1. `/api/admin-v2/bootstrap` расширяется полями `permissions: string[]`,
   `flags: Record<string, boolean>`, `available_modules: string[]`. Значения
   вычисляет Backend из пользователя, роли, компании и настроек окружения.
2. Route guard проверяет `meta.permission` и `meta.flag`. Если флаг выключен,
   маршрут не регистрируется или показывает страницу «модуль недоступен».
3. Sidebar, command palette и breadcrumbs строятся из одного конфигурационного
   массива `navigation.ts`, а не из трёх независимых списков.
4. Feature flags не включают backend-функции, которых нет. Флаг лишь разрешает
   показывать уже существующий серверный контракт конкретному арендатору.

## 5. Обратная совместимость

Неизменяемые контракты:

- `ARContent.unique_id` (UUID), `public_url`, `qr_code_url`, путь `/view/{id}`.
- Android deep-link `arv://view/{id}`, host `https://ar.neuroimagen.ru/view/...`.
- `/api/viewer/ar/{id}/check`, `/manifest`, `/active-video` и JSON-ключи манифеста.
- `manifest_version = "1"`.
- Legacy `/admin` и все его route handler до отдельного релиза отката.

Любое изменение `Video`, `ARContent` или правил выбора видео должно проверяться
на тестовом QR-коде и манифесте до выкладки.

## 6. Этапы развития

| Этап | Содержание | Готовность |
|---|---|---|
| 1. Аудит | Карта API/моделей, проверка ролей и ротации | выполнен в этих документах |
| 2. База | Единая навигация, breadcrumbs, flags, error boundary, UI-кит | следующий |
| 3. Перенос | AR-объекты, видео, проекты, организации, хранилища, ротация, расписания, настройки | частично готово |
| 4. Улучшение контента | Визуальный календарь, симулятор, предпросмотр, конфликты, история, диагностика | не начато |
| 5. Будущие модули | Клиенты, заказы, шаблоны, AI, баланс, платежи, расширенная аналитика | проектируется |

## 7. Карточка модуля «Архитектура»

| Поле | Значение |
|---|---|
| Текущее состояние | Vue SPA работает параллельно с legacy; доменная структура ещё не введена; flags и breadcrumbs отсутствуют |
| Существующие API | `/api/admin-v2/bootstrap`, `/api/admin-v2/dashboard`, `/api/admin-v2/search`, `/api/auth/logout` |
| Необходимые изменения | доменные папки, `navigation.ts`, backend-driven permissions/flags, error boundary, breadcrumbs, route guards |
| Зависимости | Backend bootstrap contract, RBAC-модель, дизайн-система, тесты на роли |
| Приоритет | P0 — основа для всех следующих этапов |
| Риски | случайный cutover `/admin`; рассинхрон навигации и прав; локальные фейковые данные |
| Критерии приёмки | все 16 разделов имеют статус и владельца; флаг/permission проверяются на Backend; legacyadmin доступен; нет вымышленных данных |
| Тестовые сценарии | role matrix на bootstrap, deep link с выключенным флагом, 401/403/500, проверка что `/admin` отвечает 200 |

## 8. Тестовые сценарии архитектуры

1. Суперадминистратор видит все доступные разделы; пользователь компании видит только
   разрешённые; пользователь без `company_id` не видит tenant-разделы.
2. При выключенном флаге модуля прямой переход по URL не показывает рабочий UI.
3. При 500 на aggregation endpoint отображается error state с retry, а не пустой экран.
4. После logout доступ к `/admin-v2/*` и `/api/admin-v2/*` требует повторного входа.
5. `/admin`, `/api/health`, `/view/{demo}` и legacy login продолжают работать без измений.
