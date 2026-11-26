# V-Portal — архитектура AI-генераций

Статус: проект на основе аудита 2026-11-26. Текущий AI pipeline в репозитории
является **заготовкой**, а не рабочей генерацией видео.

## 1. Текущее состояние

### Модель `AIJob` (`app/models/ai_job.py`)

Поля: `id`, `job_id` (UUID), `ar_content_id`, `company_id`, `status`
(`queued|processing|completed|failed`), `progress` 0–100, `model_version`,
`result` JSON, `error`, `created_by`, `created_at`, `updated_at`, `completed_at`.

### API

| Endpoint | Поведение |
|---|---|
| `POST /api/ai/process` | создаёт `AIJob` и запускает BackgroundTask |
| `GET /api/ai/jobs/{job_id}` | возвращает статус, прогресс, результат, ошибку |

Оба endpoint используют `get_current_active_user` и проверяют доступ к
`ARContent` по компании.

### Ограничение

`_process_ai_job()` в `app/api/routes/ai.py` содержит явный TODO: это имитация
прогресса 10/30/60/90/100 и сообщение «external integration required». Нельзя
показывать в V-Portal как реальную генерацию, оплату или публикацию.

## 2. Целевая модель

### 2.1 Жизненный цикл задачи

Текущие статусы `AIJob.status` недостаточны для бизнес-процесса. Целевые состояния:

`queued → reserved → processing → reviewing → ready → approved → published`

Дополнительные: `failed`, `retry_scheduled`, `cancelled`, `rejected`, `refunded`.

Совместимость: новые состояния добавляются как расширение строкового поля с
whitelist на Backend; legacy `queued/processing/completed/failed` сохраняются как
aliases до миграции.

### 2.2 Provider-agnostic adapter

```text
Admin API → GenerationService → ProviderAdapter (Kling / Runway / Stability / local)
                              → StorageService
                              → CostLedger
                              → NotificationService
```

Контракт адаптера:

- `submit(job spec) -> provider_job_id`
- `status(provider_job_id) -> normalized status/progress`
- `cancel(provider_job_id)`
- `result(provider_job_id) -> artifact metadata`
- `estimate_cost(spec) -> amount/currency`

Ни один UI-компонент не знает названия провайдера. Настройки провайдера и ключи
живут только на Backend и не попадают в bootstrap.

### 2.3 Задача и спецификация

Спецификация генерации должна включать: template id/version, prompt, negative
prompt, source image/video refs, duration, quality, aspect ratio, language,
seed, provider/model, cost estimate, order id, requester, tenant.

Исходные материалы загружаются через существующий storage layer; ссылки должны
быть внутренними или подписанными, без публичных постоянных URL.

## 3. Очередь и надёжность

- Durable queue (Celery/RQ/DB-backed worker) вместо in-process BackgroundTask.
- Idempotency key на submit, чтобы повтор запроса не создавал вторую генерацию.
- Lease/heartbeat для зависших задач; timeout и Transition в `failed`.
- Retry policy с exponential backoff и лимитом попыток.
- Cancel проверяет состояние провайдера и не меняет `published` результаты.
- Webhooks и polling adapters должны быть взаимозаменяемы.
- Лимиты параллельности для tenant/global и отдельная очередь модерации.

## 4. Модерация и ручное вмешательство

- Generated artifact не публикуется автоматически.
- Статус `reviewing` доступен контент-менеджеру/оператору AI.
- Действия: approve, reject, request regeneration, manual upload replacement.
- Все действия audit-loggable с actor, timestamp и причиной.
- Публикация делает привязку к `ARContent` через существующий video API и
  добавляет видео в ротацию только по явному действию пользователя.

## 5. Стоимость и общая инфраструктура

- `CostLedger` фиксирует provider, model, units, amount, currency, job id.
- Стоимость списывается/резервируется через Billing backend, а не через UI.
- Одна генеративная инфраструктура может обслуживать V-Portal и другие проекты
  (включая Дарагент), но tenant/project attribution обязателен.
- Provider keys и quota — в server-side settings, недоступны через `/api/admin-v2/settings`
  без super admin и маскирования.

## 6. Интеграция с заказами историй

Будущий сценарий из требований:

1. Клиент выбирает портрет и шаблон/идею.
2. Backend рассчитывает цену и создаёт заказ в `pending_payment`.
3. После подтверждённой оплаты создаётся AI job с idempotency key.
4. Результат попадает в `reviewing`, клиент видит предпросмотр.
5. После одобрения видео привязывается к AR-объекту и публикуется явно.
6. клиент выбирает manual/date/rotation через существующий playback API.

До реализации Billing и Order API шаги 2–6 в UI не показываются как рабочие.

## 7. Карточка модуля «AI-генерации»

| Поле | Значение |
|---|---|
| Текущее состояние | AIJob и два endpoint есть; воркер — placeholder с имитацией |
| Существующие API | `/api/ai/process`, `/api/ai/jobs/{job_id}` |
| Необходимые изменения | durable queue, adapters, status model, prompts/templates, cost ledger, moderation, cancel/retry |
| Зависимости | Billing, Templates, Storage, RBAC, Notification |
| Приоритет | P2 — после переноса рабочего функционала и RBAC |
| Риски | ложное обещание генерации; утечка ключей; расходы без лимитов; автопубликация без прав |
| Критерии приёмки | реальный adapter создаёт артефакт; статусы достоверны; ключи скрыты; публикация требует approval |
| Тестовые сценарии | submit idempotency, retry, cancel, timeout, moderation, cost attribution, tenant isolation |

## 8. Тестовые сценарии

1. Повторный `POST /api/ai/process` с тем же idempotency key не создаёт вторую задачу.
2. При недоступности провайдера задача переходит в `retry_scheduled`, затем `failed`.
3. Пользователь tenant A не видит задачу tenant B по `job_id`.
4. Настройки провайдера не попадают в `/api/admin-v2/bootstrap` и не маскируются неправильно.
5. Generated artifact не появляется в AR-объекте до явного approval/publish.
6. Cost record содержит job id, provider, model и currency.
