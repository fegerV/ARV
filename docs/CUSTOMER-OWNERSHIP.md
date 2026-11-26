# V-Portal — клиенты и владение AR-объектами

Статус: проект архитектуры на основе аудита 2026-11-26. Здесь различаются
**организация** (`Company`), **пользователь** (`User`) и будущий **клиент/владелец**
(`Customer`). Сейчас отдельной сущности клиента нет.

## 1. Текущее состояние

- `Company` — арендатор/организация; данные изолируются по `company_id`.
- `User` принадлежит компании через nullable `company_id`; `is_super_admin`
  даёт глобальный доступ.
- `ARContent` хранит денормализованные поля `customer_name`, `customer_phone`,
  `customer_email`, `order_number`, но не имеет FK на клиента или владельца.
- Моделей `Customer`, `Order`, `Payment`, `OwnershipGrant` нет; они были удалены
  в миграции `20260821_1200_drop_unused_models.py`.
- Публичный QR (`/view/{unique_id}`) даёт только чтение AR-сценария и не является
  токеном управления.
- Приглашения, передача прав, разделение view/manage и история прав не реализованы.

## 2. Существующие API

| Endpoint | Что даёт | Ограничение |
|---|---|---|
| `GET|POST|PUT|DELETE /api/companies*` | управление организациями | create/delete — super admin |
| `GET|POST|PUT|DELETE /api/ar-content*` | CRUD AR-объекта | tenant scope |
| `POST /api/auth/register` | создание пользователя | только super admin, компания обязательна |
| `GET /view/{unique_id}` | публичный просмотр | read-only |
| `GET /api/ar-content/by-unique/{unique_id}` | публичные данные | read-only |
| `GET /api/ar-content/{id}` | данные владельца внутри tenant | tenant scope |

## 3. Концепция

Один физический объект может иметь несколько цифровых историй. Владение относится
к объекту, а история — к содержимому и расписанию.

```
Company (организация)
  └─ Project
       └─ ARContent (физический объект, unique_id, QR)
            ├─ Video / VideoSchedule / VideoRotationSchedule
            └─ ARContentOwner (будущая связь)
                 ├─ Customer
                 └─ User (опционально)
```

Права над объектом:

- `content.view` — просмотр метрик и сценария;
- `content.manage` — загрузка видео, ротация, даты;
- `content.share` — приглашение других пользователей;
- `content.transfer` — передача владения (только super admin или текущий owner
  с отдельным подтверждением).

## 4. Безопасная активация владения

Требуется серверный сценарий, а не кнопка в UI:

1. Администратор создаёт приглашение для email/телефона и роли.
2. Backend генерирует одноразовый код: expiration, rate limit, attempt counter.
3. Код выдаётся только владельцу или администратору организации; never в QR.
4. Пользователь подтверждает код в `/admin-v2/ownership/activate`.
5. Backend в транзакции создаёт `ARContentOwner` и audit record.
6. Старый владелец теряет `content.manage` только после успешной передачи.

Публичный QR не должен:

- принимать PATCH/POST для смены владельца;
- предоставлять токен с правами admin;
- раскрывать email/телефон владельца без авторизации.

## 5. Необходимые изменения Backend

| Изменение | Приоритет | Почему |
|---|---|---|
| Модели `Customer`, `ARContentOwner`, `OwnershipInvitation`, `OwnershipAudit` | P1 | основа для прав и истории |
| Миграция `ARContent.customer_*` в `Customer` с обратной совместимостью | P1 | не ломать legacy forms |
| Permission checks `content.view/manage/share/transfer` | P1 | RBAC single source |
| Activation code service + rate limit | P1 | безопасное подтверждение |
| Audit log для смены владельца и прав | P1 | история изменений |
| API для списка клиентов и привязанных объектов | P2 | карточка клиента |
| Уведомления приглашения | P2 | интеграция с notification service |

## 6. Карточка клиента (будущая)

- Контактные данные: name, email, phone, locale, timezone.
- Статус аккаунта: active/invited/suspended.
- Приобретённые AR-объекты и роли на них.
- Заказы новых историй и запланированные истории.
- Платежи, баланс, история операций — только после billing backend.
- Уведомления и предпочтения.

Пока нет Order/Billing API, эти блоки не отображаются как данные.

## 7. Зависимости

- RBAC (`ADMIN-RBAC.md`) — без permission codes передача прав небезопасна.
- Миграции БД и обратная совместимость с legacy `/ar-content/{id}`.
- Notification service для приглашений.
- Audit trail для истории изменений.
- Будущий Billing module для истории платежей.

## 8. Карточка модуля «Клиенты и владение»

| Поле | Значение |
|---|---|
| Текущее состояние | клиентских сущностей нет; данные денормализованы в ARContent; владение = company_id |
| Существующие API | `/api/companies*`, `/api/ar-content*`, `/api/auth/register`, публичные `/view/*` |
| Необходимые изменения | Customer/Owner/Invitation/Audit модели, permissions, activation code, client API |
| Зависимости | RBAC, миграции, notifications, audit, billing |
| Приоритет | P1 |
| Риски | QR как токен управления; утечка PII; breaking legacy customer fields |
| Критерии приёмки | передача прав только после подтверждения; QR read-only; история полна; tenant isolation сохранена |
| Тестовые сценарии | cross-tenantowner, expired code, reused code, public QR mutation attempt, transfer audit |

## 9. Тестовые сценарии

1. Пользователь tenant A не может назначить владельцем AR-объект tenant B.
2. Одноразовый код повторно использовать нельзя; после expiry доступ не выдаётся.
3. Передача прав создаёт audit record с old/new owner, actor и timestamp.
4. Публичный QR не принимает mutation endpoint и не раскрывает PII.
5. Legacy AR form continues working после миграции customer-полей.
6. Владелец с `content.view` не может менять видео и ротацию.
