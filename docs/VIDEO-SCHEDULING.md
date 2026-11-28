# V-Portal — видео, расписания и ротация

Статус: аудит рабочего дерева 2026-11-26. Источники:
`app/services/video_scheduler.py`, `app/models/video.py`,
`app/models/video_schedule.py`, `app/models/video_rotation_schedule.py`,
`app/api/routes/rotation.py`, `app/api/routes/videos.py`,
`app/api/routes/viewer.py`, `admin-frontend/src/components/ar-content/RotationPanel.vue`.

## 1. Назначение документа

Календарь и ротация — центральный инструмент V-Portal. Документ фиксирует,
какие правила уже выполняет сервер, чего не делает календарь админки и какой
контракт нужен для симулятора. **Никакой отдельный алгоритм выбора видео на Vue
не создаётся**: симуляция должна вызывать ту же серверную логику.

## 2. Модель данных

### `Video`

`id`, `ar_content_id`, `filename`, `video_url`, `preview_url`, `status`
(`uploaded|processing|ready|failed`), `is_active`, `rotation_type`
(`none|sequential|cyclic` в legacy API), `rotation_order`, `rotation_weight`,
`is_default`, `subscription_end`, size/preview fields.

### `ARContent`

`active_video_id` — выбранное по умолчанию видео; `rotation_state` — счётчик
legacy-ротации; `unique_id`, `status`, `views_count`, QR/marker fields.

Важно: `active_video_id` и `Video.is_active` — разные понятия. Первое — выбор
по умолчанию, второе — участие в воспроизведении/ротации.

### `VideoSchedule`

`video_id`, `start_time`, `end_time` (TIMESTAMPTZ), `status`, `description`.
Это окна активности конкретного видео.

### `VideoRotationSchedule`

`ar_content_id`, `rotation_type` (`fixed`, `date_specific`, `daily_cycle`,
`weekly_cycle`, `random_daily`), `default_video_id`, `date_rules` JSON,
`video_sequence` JSON, `current_index`, `random_seed`, `no_repeat_days`,
`cron_expression`, `time_of_day`, `day_of_week`, `day_of_month`, `is_active`,
`next_change_at`, `last_changed_at`, `notify_before_expiry_days`.

## 3. Реализованный приоритет выбора видео

`video_scheduler.get_active_video()` проверяет уровни в таком порядке:

1. **Правила даты** (`date_rules`) — точные даты и повторяющиеся `MM-DD`.
2. **Активное окно расписания** — `video_schedules`, где
   `start_time <= now <= end_time` и `status="active"`.
3. **`VideoRotationSchedule.rotation_type`**:
   `fixed`/`date_specific` → `default_video_id`,
   `daily_cycle` → индекс по номеру дня года,
   `weekly_cycle` → индекс по `weekday()`,
   `random_daily` → детерминированный random по `seed + date`.
4. **`ARContent.active_video_id`**, если видео активно и не просрочено.
5. **Legacy-ротация** `Video.rotation_type` `sequential`/`cyclic` через
   `ARContent.rotation_state` и `rotation_order`.
6. **Первое активное непросроченное видео** по `rotation_order`, затем `id`.

На каждом уровне учитываются `is_active` и `subscription_end`.

## 4. Таблица режимов

| Режим | Где реализован | Статус | Комментарий |
|---|---|---|---|
| Manual | `PATCH .../playback-mode` + `active_video_id` | реализовано | UI передаёт `active_video_id` |
| Sequential | `Video.rotation_type` + `rotation_state` | реализовано | legacy-механизм |
| Cyclic | тот же механизм | реализовано | legacy-механизм |
| Fixed / date_specific | `VideoRotationSchedule` | реализовано | `default_video_id` |
| Daily cycle | `video_scheduler` | реализовано | день года modulo length |
| Weekly cycle | `video_scheduler` | реализовано | `weekday()` modulo length |
| Random daily | `video_scheduler` | реализовано | `random.seed(f"{seed}_{date}")` |
| Weighted random | `Video.rotation_weight` + `random.choices` | реализовано | веса учитываются в random_daily |
| Date rules | `date_rules` JSON | реализовано | точные и ежегодные даты |
| No-repeat | `no_repeat_days` | только хранится | scheduler не читает |
| Cron/time_of_day/day_of_week/day_of_month | поля schedule | только хранятся | scheduler не читает |
| Notification before expiry | `notify_before_expiry_days` | только хранится | scheduler не читает |
| Timezone-aware recurrence | — | не реализовано | используется server-local date / UTC |
| Cross-video conflict detection | — | не реализовано | проверка только внутри видео в CRUD |

## 5. Календарь админки

SPA использует `GET /api/rotation/ar-content/{id}/calendar?month=YYYY-MM`.
Ответ: `{month, days:[{date, video_id, title, source}]}`, где `source` —
`date_rule | schedule | rotation_rule | active_default`.

Календарь является **почти-зеркалом**, но не точным:

- ищет rule через `.first()` без `is_active` и сортировки;
- сравнивает окна по датам, а не точным datetime;
- ограничивает кандидатов даты видео текущего AR-объекта;
- не включает legacy-ротацию и финальный fallback;
- сравнивает подписку по `end.date()`, а не полному datetime.

 Цель: показывать администратору, какое видео выбрано сервером. Для точной
симуляции нужен отдельный backend endpoint, использующий `get_active_video`.

## 5.1 Единый часовой пояс

`general.timezone` (проверяется как IANA-имя, например `Asia/Yekaterinburg`)
используется и календарём, и симулятором, и фактическим плеером. Абсолютные
времена в БД хранятся в UTC; локальная дата вычисляетсяresolver'ом из
`playback_clock()`. Если пояс не задан — UTC. Смена дня, ежегодные правила,
`time_of_day` и фильтры дней считаются относительно одной и той же локальной
даты, поэтому календарь и манифест не расходятся.

## 6. Симулятор воспроизведения

### Контракт (backend реализован)

```http
POST /api/admin-v2/ar-content/{id}/playback-simulate
{
  "at": "2026-12-31T18:30:00+03:00",
  "timezone": "Europe/Moscow"
}
```

Ответ:

```json
{
  "at": "2026-12-31T15:30:00Z",
  "video_id": 12,
  "filename": "new-year.mp4",
  "source": "date_rule",
  "explanations": ["date rule 12-31", "video is active", "subscription valid"]
}
```

Backend:

1. вызывает `get_active_video(ar_content_id, at=..., timezone_name=...)` — тот же
   резолвер, что использует публичный манифест; локальной логики выбора нет;
2. возвращает `source`, `schedule_id`, `expires_in` и `explanations`;
3. принимает IANA-часовой пояс и отклоняет неизвестный (`400`);
4. tenant-scoped и гарантированно не мутирует состояние ротации (`mutated: false`).

Vue показывает результат в вкладке «Ротация» карточки AR-объекта. Локальная
логика выбора в интерфейсе запрещена.

## 7. Публичная совместимость и кэш

Неизменяемо:

- `/view/{unique_id}`, `/ar/{unique_id}`, `arv://view/{id}`;
- `/api/viewer/ar/{unique_id}/check`, `/manifest`, `/active-video`;
- JSON-ключи манифеста и `manifest_version = "1"`;
- `unique_id` не меняется при замене видео.

Манифест кэшируется в Redis 30 с (`manifest:{unique_id}`), Android имеет
disk cache 1 день. С 2026-11-26 все admin-мутации, влияющие на playback
(активное видео, активность роликов, режим, расписания, ротация, замена
фото/видео, удаление), удаляют `manifest:{unique_id}` через
`app/services/manifest_cache.py`. Остальное:

1. добавить version/etag в манифест и отдавать `forceRefresh` на QR-scan;
2. документировать, что уже открытые Android-сессии обновляются не мгновенно.

## 8. Календарь как центральный инструмент

Будущие представления: день, неделя, месяц, список событий. Данные должны
поступать с Backend явно:

- `GET /api/calendar/events?from=&to=&content_id=&project_id=`
- `POST /api/calendar/events`, `PATCH`, `DELETE`, `POST /simulate`

Реализован read-only `GET /api/admin-v2/calendar/events?from=&to=&content_id=&project_id=&timezone=`.
Он обходит объекты арендатора и вызывает тот же `get_active_video`, что и
плеер, поэтому календарь и воспроизведение не расходятся. Ответ содержит
`warnings` о пересекающихся окнах разных видео и об истекающей подписке.
Диапазон ограничен 63 днями, выдача — 50 объектами. Запись событий
(`POST/PATCH/DELETE`) намеренно не реализована: правила редактируются в
существующих `/api/videos` и `/api/rotation`.

Legacy `GET /api/rotation/ar-content/{id}/calendar?month=YYYY-MM` сохранён для
совместимости и по-прежнему является приблизительным зеркалом (дата-граничная
логика). Новый глобальный календарь — точный.

## 9. Карточка модуля «Видео и расписания»

| Поле | Значение |
|---|---|
| Текущее состояние | серверная ротация и окна работают; админка редактирует их; календарь приблизительно mirrors правила |
| Существующие API | `/api/videos/*`, `/api/rotation/*`, `/api/admin-v2/ar-content/{id}/rotation`, `/api/rotation/{id}/calendar` |
| Необходимые изменения | точный simulator endpoint, conflict validation, timezone, calendar events API; cache invalidation реализована 2026-11-26 |
| Зависимости | `ARContent`, `Video`, `VideoSchedule`, `VideoRotationSchedule`, viewer manifest |
| Приоритет | P0 для simulator; P1 для расширенного календаря |
| Риски | расхождение UI и реального playback; Android disk cache может показать старое видео; конфликтующие окна |
| Критерии приёмки | simulator совпадает с playback на тестовых датах; Redis-кэш сбрасывается; legacy QR работает |
| Тестовые сценарии | date rule override, schedule window, daily/weekly/random cycle, active video, cache purge, mobile calendar |

## 10. Тестовые сценарии

1. На дату с `date_rules` календарь и симулятор показывают одно видео.
2. Пересекающиеся окна: Backend детерминированно выбирает первое и возвращает
   предупреждение о конфликте.
3. `daily_cycle` и `weekly_cycle` дают одинаковый результат в симуляторе и реальном
   `get_active_video`.
4. `random_daily` детерминирован для одной даты и seed, но различается для дат.
5. После `set-active` или `playback-mode` Redis-ключ манифеста отсутствует.
6. `/view/{unique_id}` и `/ar/{unique_id}` отвечают без ошибок после смены видео.
7. На 390 px календарь не имеет горизонтального overflow и показывает source.
