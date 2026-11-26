# V-Portal — дизайн-система Vue-интерфейса

Статус: проект на основе аудита `admin-frontend/src/assets/styles` и
`admin-frontend/src/components` (2026-11-26).

## 1. Цели

- Профессиональный тёмный интерфейс как основной, светлый режим как альтернатива.
- Плотные таблицы, быстрые действия, предсказуемые состояния.
- Единые компоненты и токены вместо локальных стилей в каждом view.
- Доступность с клавиатуры и корректная работа на 390 px.
- Не изобретать компонент, если выбранная библиотека уже даёт качественное решение.

## 2. Фактическое состояние

Токены определены в `src/assets/styles/tokens.css` и импортируются через
`main.css` в порядке: `tokens`, `layout`, `components`, `views`, `ar-detail`,
`responsive`.

Сейчас:

| Токен | светлый режим | тёмный режим |
|---|---|---|
| `--bg` | `#f3f6fb` | `#0d1220` |
| `--surface` | `#ffffff` | `#141b2c` |
| `--text` | `#162033` | `#edf2fc` |
| `--muted` | `#68748a` | `#9ca8bd` |
| `--border` | `#e2e8f1` | `#273249` |
| `--primary` | `#4f46e5` | `#818cf8` |
| `--positive` | `#0f9f6e` | `#0f9f6e` |
| `--warning` | `#d97706` | `#d97706` |
| `--danger` | `#dc3f4f` | `#dc3f4f` |

Шрифт: `Inter, ui-sans-serif, system-ui...`. Радиус по умолчанию 16 px.
Breakpoints: 1100, 820, 560 px. Есть `prefers-reduced-motion`, `:focus-visible`,
off-canvas sidebar, skeleton и анимации переходов.

### Важное расхождение с требованиями

Целевой фирменный акцент — `#00A800`. Сейчас `--primary` равен indigo.
Решение: ввести отдельный токен `--brand: #00A800` и постепенно перевести
акцентные элементы (active nav, primary button, focus ring, chart line) на
него. Не менять `--primary` одномоментно во всех экранах: сначала token mapping,
затем визуальная проверка в обоих режимах.

## 3. Принципы токенов

- Никаких hex-кодов в компонентах — только `var(--token)`.
- Семантические роли: `primary`, `brand`, `positive`, `warning`, `danger`, `muted`.
- Контраст текста не ниже 4.5:1 для обычного текста и 3:1 для крупного.
- Один токен на смысл: если «успех» и «активный» разные состояния, использовать
  разные роли, а не копировать цвет.
- Для финансовых данных соблюдать локальную конвенцию: рост — красный, падение —
  зелёный; валюта по умолчанию `¥`.

## 4. Инвентарь компонентов

| Компонент | Назначение | Состояние |
|---|---|---|
| `AppShell` | sidebar, topbar, mobile menu, user menu | готов |
| `PageHeader` | eyebrow/title/description/actions | готов, breadcrumbs не подключены |
| `PageState` | loading/error/empty/retry | готов |
| `SkeletonTable` | skeleton для таблиц | готов |
| `StatCard` | метрика, опционально sparkline | готов |
| `TrendChart` | SVG-график без внешней зависимости | готов, tooltip и sparse axis |
| `StatusBadge` | статусы AR/provider | готов |
| `PaginationBar` | page size + pagination | готов |
| `AppModal` | Teleport, focus, Escape, scroll lock | готов |
| `ConfirmDialog` | promise-based подтверждение | готов |
| `ToastHost` | уведомления с `aria-live` | готов |
| `CommandPalette` | Ctrl/⌘K, arrows, Enter | готов |
| `VideoRow`, `ScheduleEditor`, `RotationPanel` | доменные компоненты AR detail | готовы |

## 5. Целевые дополнения

| Компонент | Причина | Приоритет |
|---|---|---|
| `Breadcrumbs` | навигация в detail/create формах | P0 |
| `PermissionGate` | единая проверка прав в UI | P0 |
| `FlagGate` | скрытие модулей без API | P0 |
| `FilterBar` | единый паттерн фильтров для будущих списков | P1 |
| `DateRangePicker` | аналитика и календарь | P1 |
| `Timeline` | история изменений, заказы, AI-задачи | P2 |
| `VirtualTable` | видеотека и большие списки | P2 |
| `Code/JsonViewer` | AI prompts, логи, диагностика | P2 |

Перед добавлением библиотеки компонентов проверить, закрывают ли потребности
существующие `AppModal`, `CommandPalette`, `ToastHost` и Lucide icons. Новая
библиотека должна быть оправдана размером бандла и доступностью.

## 6. Паттерны интерфейса

### 6.1 Списки

- Server pagination через `useListState`.
- Debounce 300 мс только для поиска.
- Фильтры и page/page_size синхронизируются с URL.
- Пустое состояние объясняет причину и предлагает действие.
- Destructive action всегда через `ConfirmDialog`.

### 6.2 Формы

- Полевые ошибки 422 отображаются рядом с полем.
- Файлы: client-side validation размера/типа до загрузки, XHR progress.
- После успешной мутации — invalidate query и актуальные данные с сервера.

### 6.3 Таблицы

- Компактные строки, sticky header, горизонтальный scroll только внутри таблицы.
- Сортировка только whitelist на Backend.
- Никакой client-side пагинации поверх server page.

### 6.4 Звук/видео и календарь

- Предпросмотр видео не должен блокировать основное действие.
- Календарь показывает источник решения (date rule / schedule / rotation / default).
- Конфликты расписания показываются как предупреждение, а не как молчаливое правило.

## 7. Доступность

- Все интерактивные элементы доступны с клавиатуры; focus-visible сохранён.
- Dialog: `role="dialog"`/`alertdialog`, Escape, возврат фокуса.
- Toasts: `aria-live="polite"`.
- Чарты: `role="img"` + подпись; tooltip дублируется в тексте.
- Кнопки с иконкой имеют aria-label.
- Skeleton содержит `aria-busy`.

## 8. Карточка модуля «Дизайн-система»

| Поле | Значение |
|---|---|
| Текущее состояние | токены, базовый UI-кит, responsive и accessibility есть; brand green ещё не применён |
| Существующие API | не зависит от API; используется всеми views |
| Необходимые изменения | `--brand: #00A800`, breadcrumbs, gates, unit-тесты компонентов, визуальная регрессия |
| Зависимости | навигация, RBAC, feature flags |
| Приоритет | P0 для токенов/gates, P1 для новых компонентов |
| Риски | визуальный регресс при смене акцента; размер бандла при новой библиотеке |
| Критерии приёмки | контраст пройден; все просмотры работают в light/dark и 390 px; нет локальных hex-кодов |
| Тестовые сценарии | screenshot desktop/mobile, keyboard-only journey, focus trap, empty/error states |

## 9. Тестовые сценарии

1. Primary button, active nav и chart line используют `--brand` в обоих режимах.
2. Все modals закрываются Escape и возвращают фокус инициатору.
3. Таблица с 100 строками не вызывает горизонтальный overflow страницы.
4. На 390 px sidebar, toolbar и detail tabs остаются доступными.
5. При `prefers-reduced-motion` анимации отключены.
