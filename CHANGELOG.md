# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

### Final stabilization (2026-12-17) — PR #127, SHA `454559d`

- Backend: 667 tests passed (12 skipped) on Python 3.11 with `.env.test`.
  Media, idempotency, security, scheduling, manifest and migration tests green.
- Admin v2 (Vue 3): `vue-tsc -b` and `vite build` pass; assets emitted to
  `static/admin-v2`.
- Media: atomic staged upload keeps the previous working file as backup until
  commit; idempotent create/replace; backfill reports processed/updated/skipped/errors.
- Storage: tenant media served only through signed `/storage/...` URLs; Nginx
  `auth_request` gate retained; legacy unsigned links rejected.
- Android, iOS, physical-device and production backup/restore checks are not
  claimed here; see the integration report.

### Integration candidate (2026-12-03)

- Integrate V-Portal 1.1.1 acceptance with main/PR #126; retain legacy admin.
- Refresh saved ready/active stories with bounded network fallback and verified
  per-component media identity; preserve manifest v1 and existing public IDs.
- Persist media hashes/sizes with an additive migration and explicit bounded backfill.
- Add read-only manifest observations, schedule recheck boundaries and bounded Redis IO.
- Recover extra-video uploads across reloads using scoped idempotency keys and per-file state.
- Aggregate latest ARCore installation states in SQL with explicit global access control.
- Android: fail before downloading when the volume cannot hold the package,
  lease the generation being played so cleanup cannot delete it, and collect
  stale generations on the next preparation.
- Android: storage screen in My codes with code count, offline and cache sizes,
  largest stories, and a cache cleanup that never touches saved packages.
- Create an AR object idempotently: an optional `Idempotency-Key` on both create
  routes returns the existing object for a retried request; the admin form keeps
  the key across a reload, so a lost response cannot duplicate content.
- See `docs/INTEGRATION_2026_12_03.md` for evidence and outstanding release gates.

### Последние блокирующие ошибки (2026-12-01)

- `QrScannerActivity`: `@androidx.annotation.OptIn(ExperimentalGetImage)` на методе
  `processImage()` вместо file-level OptIn.
- `get_videos_with_active_schedules()`: отдельный `now_naive` для
  `subscription_end` (TIMESTAMP WITHOUT TIME ZONE); `now` (aware) остаётся для
  окон расписания — исправлена ошибка asyncpg при реальной PostgreSQL.
- Playwright: `unique_id` берётся из поля API (добавлен в create-схему), а не
  из разбора `public_link`; проверка UUID и согласованности деталей.
- Backend CI: PostgreSQL integration-тесты воспроизведения и media queue
  запускаются в job `postgres-migrations` через `TEST_DATABASE_URL`.

### Устранение блокирующих ошибок (2026-11-30)

- `FullFileDownloader`: корректный цикл попыток (403→refresh→новый запрос),
  проверка Content-Range, отказ публикации после неудачного HTTP-ответа,
  атомарная замена через `Files.move` без удаления предыдущего файла.
- `LogRedactor`: раздельные тесты для URL/email/UUID/секретов/IP/исключений;
  технические данные в логи, пользовательский UI — только строки ресурсов.
- `get_videos_with_active_schedules()`: GROUP BY подзапрос вместо
  `SELECT DISTINCT … ORDER BY` по колонке join — совместимо с PostgreSQL;
  добавлены PostgreSQL integration-тесты расписаний и manifest.
- Android CI: assembleRelease, jarsigner+bundletool для AAB, apksigner для APK,
  без `|| true`/`tail`; debug APK + test/lint reports всегда публикуются.
- Playwright CI: production Vue bundle через artifact, проверка index/assets,
  login/bootstrap/QA-проекта, сохранение report/screenshot/trace/server log.
- Docker smoke: `--exit-on-error` для pg_restore, проверка media jobs,
  manifest v1/заголовков/QR PNG, head-миграции и сохранности расписаний.
- Инструкции деплоя разделены на systemd/Nginx/venv и production Docker.

### V-Portal 1.1.0 (Android, в работе)

- Добавлен ручной workflow `Android build (manual / release)` для сборки APK
  или подписанного AAB с проверкой подписи.
- Добавлены чек-листы: `docs/SERVER_DEPLOY_CHECKLIST.md` (обновление сервера)
  и `docs/VPORTAL_110_PHYSICAL_TEST.md` (физическая приёмка офлайн-режима).

- Безопасные ошибки: пользовательские сообщения строятся только из строковых
  ресурсов; URL/IP/HTTP-коды/тексты исключений удалены из UI, добавлен
  `LogRedactor` для логов.
- Версия увеличена до `1.1.0` (`versionCode = 7`); `applicationId` и подпись
  сохраняются.
- Foundation офлайн-контента: `DownloadState`, `OfflineFileStore` (`.part`,
  атомарный rename, size/checksum), `FullFileDownloader` (Range resume, cancel,
  retries, refresh 403), `SavedCodeStore` (дедупликация по UUID), JVM-тесты.
- Viewer Manifest v1 дополнился необязательными полями ревизий/размеров/срока
  офлайн-доступности; старые клиенты их игнорируют.
- Добавлены `docs/V-PORTAL-1.1.0-PLAN.md` и
  `docs/OFFLINE-CONTENT-ARCHITECTURE.md`; CI Android запускает unit-тесты и lint.
- Плавающий режим: единое состояние звука (не два независимых volume), кнопка
  mute/unmute, задержка 250 мс против мерцания, пауза плееров в onPause.
- Нижняя панель AR: компактные 48dp-иконки, content descriptions, индикатор и
  таймер записи, учёт WindowInsets.
- Backend: `POST /api/analytics/mobile/device-diagnostics` и раздел Admin v2
  «Совместимость устройств» (счёт по уникальным installation_id).
- Реальный прогресс загрузки в UI (StateFlow, процент/МБ, indeterminate без
  имитации таймером), экран «Мои коды» с фильтрами/поиском/действиями.
- Клиентская диагностика ARCore: необязательная проверка без запроса установки,
  локальная очередь событий, отправка через WorkManager с ограничением по сети.
- Клиентские аналитические события (`qr_scan_success`, download lifecycle,
  `offline_playback_started`, marker/floating/recording) складываются локально
  и отправляются WorkManager; `/api/mobile/events` получил `event_id` с
  дедупликацией и расширенный список типов.
- **Офлайн-воспроизведение пока НЕ объявляется готовым**: нет проверки на
  физическом устройстве в авиарежиме; не выполнены сценарии прерванной
  загрузки, повреждённого файла и замены видео при том же UUID.

### Фиксация релизных ошибок (2026-11-28)

- Playwright CI: миграции и тестовый сервер теперь читают `.env.test`
  (`SECRET_KEY` больше не отсутствует), проект QA создаётся явно, сценарий
  загружает фото/видео через форму Vue и получает QR из экрана успеха.
- Docker smoke: `PGPASSWORD` для pg_dump/createdb/pg_restore; проверки
  разделены на чистую БД, backup+restore, обновление схемы и сохранность
  AR-объекта/QR/UUID/видео/расписаний; добавлены login/bootstrap/manifest.
- `seed_defaults()`: атомарные conditional INSERT + advisory lock; существующие
  пароли, пути хранилища и компании не перезаписываются; добавлены тесты
  конкурентности и идемпотентности.
- `media_queue`: heartbeat/lease, проверка владельца, отказ от устаревших
  превью при удалении/замене видео, `dead` для исчерпавших попытки,
  идемпотентный `force=True`, rollback и очистка temp-файлов.
- `rotation_applies()` получает нормализованное время и в обычном Viewer;
  `/manifest` отдаёт `Cache-Control: private, no-store`; PUT rotation
  проверяет принадлежность видео так же, как POST.

### Стабилизация Admin v2 (2026-11-28)

- **Безопасность зависимостей**: `python-jose` и `ecdsa` (PYSEC-2026-4298,
  PYSEC-2026-1325) заменены на PyJWT + cryptography; выданные HS256-токены
  продолжают работать (покрыто фиксированным токеном в тесте).
- **Создание AR-объекта**: `Video.id` теперь получается через `flush()` до
  постановки задачи в очередь; добавлен HTTP-интеграционный тест загрузки
  фото/видео с проверкой БД, QR, манифеста и очереди.
- **Очередь медиа**: atomарный захват с lease/heartbeat, дедупликация на уровне
  БД, ограниченные повторы, непрерывный worker, восстановление зависших
  `processing`, поддержка `yadisk://`, корректные `Video.status` и
  `thumbnail_path`, инвалидация кеша после коммита, исчезло дублирование с
  `BackgroundTasks`.
- **Воспроизведение**: единый IANA-пояс для календаря/симулятора/плеера,
  CAS для rotation state, динамические ответы не кэшируются, `/manifest`
  никогда не отдаёт 304.
- **Безопасность API**: права проверяются и при прямых вызовах legacy-хендлеров;
  rotation отклоняет чужие video ID; AI-генерация отключена по умолчанию;
  тексты внутренних исключений не возвращаются клиенту.
- **CI**: Playwright critical journey в Admin v2 CI; новый workflow Docker
  production build + container smoke с PostgreSQL, Redis и FFmpeg.

Крупная работа по надёжности бэкапов и восстановлению (2026-08-20 … 2026-09-16).

### Added
- **Восстановление одной командой**: `deploy/backup/recover.sh --backup-id N --target-db X`,
  с `--cutover` и автооткатом при неудаче. Ручные шаги остались как запасной путь.
- **`restore --from-file <артефакт>`** — восстановление, когда БД потеряна полностью:
  не читает БД вообще (токен хранилища лежит в самой БД), нужен только файл.
- **`verify --from-file` / `drill --from-file`** — проверка и пробное восстановление
  на любой машине, где есть `age`; ключ не обязательно монтировать на прод.
  `--record-as <id>` закрывает алерт, записывая результат в `backup_history`.
- **Скачивание артефакта вручную**: `backup download` и кнопка в админке.
- **Бэкап медиа** (`restic`, ежедневно 03:30) и **архив секретов** (`tar` + `age`, вс 04:00).
- **Шифрование дампов** (`age`, X25519); приватный ключ хранится **вне** сервера.
- **GFS-лестница хранения** 7 ежедневных / 4 недельных / 12 месячных / 3 годовых
  (`app/services/backup_rotation.py`) — даёт точку восстановления месячной давности,
  чего правило «N новейших копий» не умело.
- **CLI** `app/cli/backup.py`: `db`, `media`, `secrets`, `verify`, `verify-media`,
  `drill`, `restore`, `download`, `status`, `notify`. (Подкоманд `run` и `list` нет —
  запуск делают `db`/`media`/`secrets`, а список отдаёт `restore.sh --list`.)
- **Метрики бэкапов** Prometheus (`app/services/backup_metrics.py`): возраст,
  длительность, размер, счётчик провалов, timestamp последнего drill.
  ⚠️ **Алертов по бэкапам в `prometheus/alert.rules.yml` нет** — там только
  `HighAPIResponseTime`, `CeleryQueueBacklog`, `PostgresHighConnections`;
  сам `prometheus.yml` остался шаблоном под docker-compose (`app:8000`,
  `postgres-exporter`) и на прод-хосте не развёрнут. Единственный реально
  работающий алерт — **`Backup job failed`** через `OnFailure=` systemd
  (`python -m app.cli.backup notify`). Ни «бэкап устарел», ни «drill просрочен»
  автоматически не сигналят.
- **Юниты и таймеры** systemd: db, медиа, секреты, verify, drill.
  `arv-backup-db.timer` поставлен на прод 2026-09-16 — он страхует случай
  «приложение лежит в 03:00» и делит `flock` с планировщиком внутри приложения,
  поэтому дамп за сутки остаётся один.
- **Руководство по бэкапам в справке админки.** Раздел «Резервные копии и восстановление»
  (`templates/help/partials/backups_section.html`) описывает, что попадает в копии, как
  настроить расписание и лестницу хранения, как создать копию вручную и как проверить,
  что она пригодна. Операторская часть — восстановление из копии, включая путь через
  `--from-file`, когда БД потеряна, — показывается только супер-админам: остальным
  выводится пояснение, что восстановление выполняет администратор. Причина простая:
  `/backups` и вкладка настроек и так супер-админские, а пути хоста и CLI-команды
  в справке, доступной любому тенанту, — лишняя выдача.

### Changed
- **Админка теперь управляет тем, что действует.** Вкладка «Бэкапы» выводит четыре поля
  GFS-лестницы; ранее она показывала `backup_retention_days` / `backup_max_copies`,
  которые ротация игнорирует, а саму лестницу изменить через интерфейс было нельзя.
- **Планировщик сериализован между процессами** общим `flock` на `/var/lock/arv-db.lock`
  (тот же файл, что и в `deploy/backup/backup-db.sh`), поэтому число воркеров gunicorn
  больше не влияет на число бэкапов.
- Тесты запускаются герметично через `scripts/run_tests.sh` (подгружает `.env.test`),
  а не наследуют боевой `.env`.

### Fixed
- **Восстановление не работало вообще**: `download_backup()` вызывал `save_file()`
  (метод загрузки) вместо `get_file()` → `FileNotFoundError` в `verify`, `drill`, `restore`.
- **Дамп не восстанавливался** без `--no-owner`.
- **Дублирование бэкапа между воркерами**: два процесса gunicorn считали одно имя артефакта,
  загружали в один ключ, писали две строки истории, а ротация удаляла файл вместе со строкой —
  оставалась запись `status=success` на несуществующий артефакт (404). Исправлено локом
  и микросекундной точностью имени.
- **`verify`/`drill` больше не «кричат волком»**, когда дамп зашифрован, а ключа на проде нет:
  честно сообщают `skipped` / `no_identity` вместо ложного провала.
- Задача бэкапа секретов падала и светила `SECRET_KEY` в логах.
- `JobLock` стал fail-safe: недоступность лок-файла больше не блокирует бэкап навсегда.
- Шаблонизация на современном Starlette; 24 устаревших теста починены.
- Тесты больше не пишут в рабочее дерево и не хардкодят диск `E:`.
- **`/api/backups/*` больше не доступен обычному пользователю.** Четыре эндпоинта
  (`run`, `history`, `status`, `DELETE /{id}`) принимали любого аутентифицированного и
  скоупились по `backup_history.company_id` — колонке «чей Яндекс.Диск хранит артефакт»,
  а не «чей тенант владеет данными». Пользователи компании-хранилища могли запускать,
  перечислять и удалять бэкапы платформы, хотя `/backups` и вкладка настроек, стоящие
  перед тем же API, были супер-админскими. Теперь все пять эндпоинтов требуют
  `require_super_admin` (как и `download`); регрессия закреплена
  `test_backup_endpoints_reject_non_super_admin`.

### Security
- Устранены находки аудита **ARV-001 … ARV-039**: IDOR/BOLA, обход CSRF-исключений,
  отсутствие tenant-scope в списках и формах (компании, проекты, AR-контент, хранилище,
  дашборд, аналитика), утечка ростера компаний.
- Удалён `/debug/storage-test`, светивший пути файловой системы в продакшене.
- Удалён утёкший `/tmp/ARV_deploy.tar.gz` (305 МБ, режим `0644`, содержал `.env` и TLS-ключ).
  ⚠️ Ротация затронутых секретов — отдельная задача, порядок описан в `docs/RESTORE_RUNBOOK.md`.

### Verified on production (2026-09-16)
- **Зашифрованный дамп действительно восстанавливается.** Ключ `age` примонтирован
  на хост, и на актуальном id: `verify` → `checksum=ok toc=ok entries=150 tables=30`;
  `drill` → 15 таблиц; `download --decrypt` → 69 028 Б; `verify --from-file` → 150 записей;
  `restore --from-file --create-db` → 15 таблиц, `ar_content` = 61 строка. Прод не тронут,
  временная БД и plaintext-файл удалены, ключ с хоста снят. До этого проверялись только
  незашифрованные дампы, поэтому пригодность актуальных бэкапов была гипотезой.
- **Дубликат бэкапа закрыт.** Два параллельных процесса на том же entry point, что
  выполняют два воркера gunicorn: один сделал дамп, второй написал
  `scheduled_backup_skipped reason=another_process_is_running_it`. Оба видят один
  лок `/var/lock/arv-db.lock`. Новая строка за сутки ровно одна, «success без артефакта» — 0.
- **`arv-backup-db.timer` установлен и проверен боевым `systemctl start`** → `Result=success`.
  Следующий запуск 2026-09-17 03:00 MSK.

## [2.2.0] - 2026-08-19

### Security
- **IDOR/BOLA Protection**: Added `company_id` to `User` model and `user_id` to `Notification` model
- **Authorization dependencies**: Created `require_company_access`, `require_resource_access` in `app/api/deps_authz.py`
- **Ownership checks**: Applied company-based access control to all protected endpoints (companies, projects, ar_content, videos, notifications, storage, analytics, backups, rotation, oauth, settings)
- **List endpoint filtering**: All list endpoints now filter by user's company_id; super-admins bypass filter
- **Super-admin support**: `is_super_admin` flag for full access across companies
- **Test coverage**: Added `tests/test_idor_security.py` with 12 security tests

### Changed
- `seed_defaults()` now assigns `company_id` and `is_super_admin=True` to default admin
- Protected route handlers now require `current_user` and sometimes `company` dependencies

## [2.1.0] - 2026-02-15

### Added
- **Database Backup System**: automated PostgreSQL backups to Yandex Disk
  - `BackupService` — pg_dump → gzip → upload to YD → rotation
  - `APScheduler` integration — cron-based scheduling (daily / 12h / weekly / custom)
  - Backup history model (`backup_history` table) with status tracking
  - API endpoints: `POST /api/backups/run`, `GET /history`, `GET /status`, `DELETE /{id}`
  - Admin UI: new "Бэкапы" tab in Settings with configuration form, manual trigger, history table
  - Automatic rotation by retention days and max copies
- **Yandex Disk Storage Provider**: upload/download/proxy for company files via YD API
  - Per-company storage provider selection (local / yandex_disk)
  - HTTP Range header proxy for video seeking from YD
  - Video upload to YD with automatic thumbnail generation
- **Multi-size WebP Thumbnails**: video thumbnails in 3 sizes (150×112, 320×240, 640×480)
- **Video Management**: upload additional videos, delete videos, regenerate thumbnails
- **Lightbox Improvements**: high-res portrait photos, video player in lightbox

### Changed
- Settings page: added "Бэкапы" tab alongside general, security, AR
- `AllSettings` schema now includes `BackupSettings`
- `SettingsService` extended with `update_backup_settings()`
- Application lifespan now starts/stops APScheduler

### Fixed
- **Dashboard crash** (`dashboard_data_error`): datetime naive/aware mismatch when querying `ar_view_sessions` — switched to `datetime.utcnow()` for naive column compatibility
- **Project update crash**: undefined `description` variable in `projects.py` form error handler (lines 529, 584)
- **Notification delete**: missing `await` on `db.delete()` in `notifications.py`
- **Query params crash**: uncaught `int()` on invalid pagination params (`?page=abc`) in companies, projects, ar-content list pages
- **Yandex Disk `DiskPathFormatError`**: `_ensure_directory` now skips `app:` as directory
- **Video proxy streaming**: rewrote YD proxy to support HTTP Range requests (partial content 206)

### Security
- Removed debug endpoint `/debug/storage-test` (leaked filesystem paths in production)
- Added `get_current_active_user` auth dependency on all backup API endpoints
- Input validation: clamped `backup_retention_days` and `backup_max_copies` to positive values
- `pg_dump` timeout (10 min) to prevent hanging on unresponsive database

### Removed
- `temp_page.html` — temporary file
- `requirements_minimal.txt` — outdated subset
- `WORK_DESCRIPTION.md` — one-time work report
- `scripts/backup/cron-backups.example` — replaced by APScheduler
- `scripts/backup/continuous-backup.sh` — replaced by APScheduler
- `scripts/backup/backup-test.sh` — replaced by APScheduler
- `docs/VIDEO_ROTATION_ANALYSIS.md` — one-time analysis
- `docs/COMPETITOR_ANALYSIS_OJV_WEBAR.md` — one-time analysis
- `docs/FIX_PREVIEW_LINKS_QR.md` — resolved fix report

## [2.0.1] - 2026-02-14

### Added
- **Video Playback Modes**: manual, sequential, cyclic rotation
- **Automatic Video Rotation**: videos switch after playback ends in AR viewer
- Playback mode API endpoint

### Fixed
- Rotation state not updating in viewer
- Sequential mode returning wrong video
- Video rotation type values corrected

## [2.0.0] - Initial Release

### Features
- User management and JWT authentication
- Company and project management
- AR content creation and management
- Media file storage and management
- AR marker generation
- Preview and thumbnail generation
- OAuth integrations (Yandex)
- API documentation (Swagger/OpenAPI)
- Docker containerization
- Automatic database migrations (Alembic)
- Notification system
- Analytics and statistics dashboard
