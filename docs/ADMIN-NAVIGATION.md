# V-Portal — навигация административного интерфейса

Статус: проект на основе аудита `admin-frontend/` и Backend 2026-11-26.
Источники: `src/router.ts`, `src/components/AppShell.vue`,
`src/components/CommandPalette.vue`, `app/main.py`, `docs/ADMIN_V2_PLAN.md`.

## 1. Принципы

- Один источник истины для пунктов меню — `src/app/navigation.ts` (внедрить).
- Пункт меню доступен только если выполнены три условия: пользователь
  аутентифицирован, у него есть permission и модуль включён флагом Backend.
- Маршрут может существовать, но быть скрытым: прямой URL всё равно проверяется
  route guard. Сокрытие пункта не является защитой.
- Каждый раздел имеет стабильный URL, breadcrumbs и состояние фильтров в URL.
- Разделы будущих модулей не показываются как рабочие, пока нет серверного API.

## 2. Текущая навигация

Сейчас в `AppShell.vue` два блока: рабочее пространство (Обзор, Компании,
Проекты, AR-контент, Аналитика, Уведомления) и система (Хранилище, Резервные
копии, Журнал системы, Настройки). Command palette повторяет этот список и
добавляет tenant-scoped поиск через `/api/admin-v2/search`.

Роутер (`src/router.ts`): все 14 маршрутов lazy, catch-all 404, `meta.superAdmin`
на `/backups`, `/logs`, `/settings`.

## 3. Карта разделов V-Portal

| Раздел | Целевой маршрут | Текущее состояние | Backend-основа | Видимость |
|---|---|---|---|---|
| Главная | `/admin-v2` | Реализовано: metriques, тренд 14 дней, backup health | `/api/admin-v2/dashboard` | все активные пользователи |
| AR-объекты | `/admin-v2/content` и `/content/:id` | Реализовано: список, форма, detail workspace | `/api/ar-content*`, `/api/videos*`, `/api/rotation*`, `/api/admin-v2/ar-content/{id}/rotation` | tenant scope |
| Видеотека | `/admin-v2/video-library` | Частично: управление видео внутри AR-объекта, отдельного раздела нет | `/api/videos/ar-content/{id}/videos`, CRUD видео | tenant scope |
| Календарь | `/admin-v2/calendar` | Частично: месячный календарь внутри ротации AR-объекта, read-only представление | `/api/rotation/ar-content/{id}/calendar` | tenant scope |
| Ротация | `/admin-v2/rotation` | Частично: вкладка в AR-объекте | rotation API + admin-v2 rotation read | tenant scope |
| Проекты | `/admin-v2/projects` | Реализовано: список, CRUD, фильтры | `/api/projects*` | tenant scope |
| Организации | `/admin-v2/organizations` | Реализовано под именем «Компании» | `/api/companies*` | чтение — tenant, создание/удаление — super admin |
| Клиенты | `/admin-v2/clients` | Не реализовано; отдельной модели нет | только поля `ARContent.customer_*` | будущий модуль |
| Заказы | `/admin-v2/orders` | Не реализовано; модели Order нет | — | будущий модуль |
| AI-генерации | `/admin-v2/ai` | Не реализовано в UI; Backend имеет placeholder | `/api/ai/process`, `/api/ai/jobs/{id}` | будущий модуль |
| Шаблоны историй | `/admin-v2/templates` | Не реализовано | — | будущий модуль |
| Финансы | `/admin-v2/finance` | Не реализовано; баланса и транзакций нет | `/api/analytics/overview.revenue` сейчас всегда `0.0` | будущий модуль |
| Аналитика | `/admin-v2/analytics` | Реализовано: период, тренд, браузеры, устройства, модели, компании, топ-контент, CSV | `/api/admin-v2/analytics`, `/api/analytics/ar-content/{id}` | tenant scope |
| Интеграции | `/admin-v2/integrations` | Частично: секция настроений Integrations и Yandex OAuth в legacy | `/api/admin-v2/settings/integrations`, `/api/oauth/*`, `/api/companies/{id}/yandex-*` | super admin / владелец компании |
| Хранилища | `/admin-v2/storage` | Реализовано: подключения, тест, статистика | `/api/storage/*` | запись — super admin |
| Система | `/admin-v2/system/*` | Реализовано: backups, logs, settings, health в Backend | `/api/backups/*`, `/api/admin/logs`, `/api/health/status`, `/api/admin-v2/settings` | super admin |

## 4. Структура конфигурации навигации

```ts
type NavItem = {
  id: string
  title: string
  path: string
  icon: Component
  group: 'workspace' | 'content' | 'commerce' | 'system'
  permission?: string
  flag?: string
  superAdmin?: boolean
  legacyFallback?: string
}
```

`navigation.ts` используется тремя потребителями: sidebar, command palette и
breadcrumbs. Route records импортируют тот же список через `meta.navId`, чтобы
не дублировать названия.

## 5. Поведение

### 5.1 Command palette

- Ctrl/⌘K открывает palette; поиск по разделам и tenant-scoped результатам
  `/api/admin-v2/search` (companies/projects/content).
- Пункты с выключенным флагом не показываются.
- Enter ведёт на маршрут; Escape закрывает.

### 5.2 Breadcrumbs

`/admin-v2/companies/12` → Главная / Организации / ООО «Пример».
Последний сегмент подставляется из загруженной сущности; пока данные грузятся,
показывается skeleton.

### 5.3 Мобильная навигация

Sidebar превращается в off-canvas меню (viewport 820 px и меньше), overlay
закрывает меню. Каждый раздел сохраняет работоспособность на 390 px без
горизонтального overflow.

### 5.4 Quick actions на главной

Только реальные операции: создать AR-объект, запустить backup (super admin),
открыть календарь, проверить storage. Кнопки будущих модулей скрыты до появления API.

## 6. Flag и permission pipeline

1. Backend `/api/admin-v2/bootstrap` возвращает `user`, `permissions`, `flags`.
2. Pinia session store сохраняет их в памяти.
3. `navigation.ts` фильтрует пункты.
4. `router.beforeEach` проверяет `meta.permission`/`meta.flag` и эту же сессию.
5. Компонент экрана повторно проверяет критические действия через API-ошибку 403.

## 7. Карточка модуля «Навигация»

| Поле | Значение |
|---|---|
| Текущее состояние | Три независимых списка навигации; 10 рабочих разделов; flags/breadcrumbs отсутствуют |
| Существующие API | `/api/admin-v2/bootstrap`, `/api/admin-v2/search` |
| Необходимые изменения | единый `navigation.ts`, permissions/flags в bootstrap, breadcrumbs, consolidated guards |
| Зависимости | RBAC-модель, design system, feature flag storage |
| Приоритет | P0 |
| Риски | рассинхрон меню и прав; раскрытие будущих модулей; поломка deep links |
| Критерии приёмки | 16 разделов описаны; все видимые пункты имеют API; legacy admin не тронут |
| Тестовые сценарии | role visibility, flag off, deep link, palette search, mobile menu, breadcrumbs |

## 8. Тестовые сценарии

1. Super admin: видны все 16 разделов, но будущие — с пометкой «модуль готовится».
2. tenant admin: organization scope, системные разделы скрыты.
3. editor/user: только чтение разрешённых разделов; destructive actions скрыты.
4. Пользователь без компании: ни одного tenant-раздела, пустой безопасный dashboard.
5. При `flag=orders=false` прямой `/admin-v2/orders` не показывает рабочий UI.
6. На 390 px меню открывается/закрывается, нет горизонтального скролла.
7. Search находит AR-объект только своей компании.
