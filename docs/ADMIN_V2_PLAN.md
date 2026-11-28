# Admin v2 production migration plan

## Goal

Replace the server-rendered administration UI with a fast, accessible Vue 3
application while keeping the current FastAPI backend, tenant isolation and
cookie/CSRF security model. The legacy UI stays available until every critical
workflow has passed production acceptance.

## Architecture

- Vue 3 + TypeScript + Vite application in `admin-frontend/`.
- Production assets are built into `static/admin-v2/` and served by FastAPI.
- SPA entry point is `/admin-v2`; all API traffic stays same-origin.
- Authentication remains in the HttpOnly `access_token` cookie. The API client
  mirrors the existing CSRF cookie into the `X-CSRF-Token` header.
- Existing `/admin`, Jinja, htmx and Alpine routes remain a rollback path.
- New admin-specific aggregate/settings endpoints live below `/api/admin-v2`.

## Delivery stages

### Stage 1 - platform and vertical slice

- [x] Vue/Vite/TypeScript foundation and production build.
- [x] Responsive shell, navigation, global search and dark mode.
- [x] Same-origin session bootstrap, 401 handling and logout.
- [x] Optimized dashboard aggregate API.
- [x] Companies, projects and AR-content lists with server pagination.
- [x] Analytics, notifications, storage, backups and logs workspaces.
- [x] JSON settings API and settings editor.
- [x] FastAPI SPA fallback and container build integration.
- [x] Unit/build checks and backend API tests.

### Stage 2 - complex editing workflows

- [x] Company and project create/edit/delete flows.
- [x] AR-content create/edit form with file validation and upload progress.
- [x] AR-content details with media, public links and deletion.
- [x] Full video schedule/rotation editor parity with the legacy detail page.
- [ ] Resumable/object-storage uploads for large videos.
- [ ] Durable background job queue for image/video processing.

## Refactor notes (2026-11-25)

The first working slice was compressed into 12 dense single-file views with
three separate debounce implementations and a 284-line stylesheet. It has been
restructured without changing the legacy admin:

- `src/composables/useListState.ts` owns pagination, debounced filters, URL
  synchronization and page size for every list view.
- `src/composables/useFeedback.ts` provides shared toasts and promise-based
  confirmations; `window.confirm` is no longer used.
- Shared UI: `AppModal`, `ConfirmDialog`, `ToastHost`, `CommandPalette`,
  `SkeletonTable`, `StatCard` and a dependency-free SVG `TrendChart`.
- Styles are split into `tokens`, `layout`, `components`, `views` and
  `responsive` modules imported in cascade order from `main.css`.
- Dropdowns use bounded `/api/admin-v2/options/*` endpoints instead of a
  `page_size=50` company page; the palette uses tenant-scoped
  `/api/admin-v2/search`.
- The settings field schema moved to `src/data/settingsSchema.ts`.
- Dashboard aggregates now include a 14-day view trend and super-admin backup
  health; the analytics endpoint reuses the shared day-bucketing helper.

### AR-content detail workspace

The detail page is now a small feature module rather than one long view:

- `src/views/ARContentDetailView.vue` owns tab state and destructive-action
  confirmation; `src/composables/useArContent.ts` owns all queries, mutations,
  cache invalidation and the shared busy/toast wrapper.
- `DetailHero`, `MarkerPanel`, `LinksPanel`, `InfoPanel`, `VideoPanel`,
  `VideoRow`, `ScheduleEditor` and `RotationPanel` split the page by workflow.
  Layout lives in `src/assets/styles/ar-detail.css`.
- Overview covers marker validation, photo replacement, activity metrics,
  public/unique links, UUID and QR export. Videos covers upload, playback mode,
  active video, subscription dates, rotation type, rotation participation,
  thumbnails and per-video schedule windows. Rotation covers defaults, ordered
  sequence, date/cron rules, no-repeat/expiry settings and a monthly calendar.
- The “Активное” badge follows `ARContent.active_video_id`; the switch shows
  `Video.is_active` (participation in rotation). Manual playback now sends
  `active_video_id`, while sequential/cyclic send `active_video_ids`.
- `GET /api/admin-v2/ar-content/{id}/rotation` was added as the missing
  tenant-scoped read endpoint. The legacy `/admin` detail page remains the
  rollback path and is linked from the new hero and rotation tab.
- The rotation calendar initially referenced non-existent `Video.schedule_start`
  and `Video.title` attributes. It now reads windows from `video_schedules`,
  uses `Video.filename`, and mirrors the scheduler's priority: date rules →
  schedule windows → rotation type (fixed/date/cycle/random) → active video.
  Each day also reports the source used.

### Analytics workspace

- `/api/admin-v2/analytics` now returns a continuous, zero-filled daily series
  for exactly `days` calendar dates ending today; the summary query uses the
  same midnight-based window. Tenant scoping is applied to every breakdown.
- The response adds browsers, device models, company activity, generated
  timestamp and a tenant-scoped `ARContent.views_count` fallback for top content.
- `AnalyticsView.vue` adds period switching, CSV export, breakdown cards,
  company table, richer top-content cards and mobile-safe grids.
- Smoke now checks period switching, continuous dates, summary/chart agreement,
  breakdowns, CSV button and 390px overflow; screenshots are written to
  `artifacts/admin-v2-qa/`.

### V-Portal architecture documents

The larger V-Portal design is documented separately, without changing runtime
behaviour: `ADMIN-ARCHITECTURE.md`, `ADMIN-NAVIGATION.md`,
`ADMIN-DESIGN-SYSTEM.md`, `ADMIN-API-MAP.md`, `ADMIN-RBAC.md`,
`VIDEO-SCHEDULING.md`, `CUSTOMER-OWNERSHIP.md`,
`AI-GENERATION-ARCHITECTURE.md`, `BILLING-ARCHITECTURE.md` and
`PRODUCT-ROADMAP.md`. They record current implementation, API contracts,
dependencies, risks, priorities and acceptance tests. No future module is
enabled in code by these documents.

### Stage 3 - production acceptance and cutover

- [x] CDP smoke journey on a disposable DB: desktop and 390px viewports,
      command palette search/navigation, modal open/Escape, all primary routes,
      AR detail hero/tabs/marker validation, no console errors or HTTP 4xx/5xx.
- [ ] Playwright desktop and narrow-viewport journeys against a disposable DB.
      CDP smoke covers the same desktop/390px journeys today; Playwright is still
      a separate release gate.
- [x] Permission matrix for super admin, tenant admin, editor and viewer roles.
- [x] Failure-path acceptance: 401 login redirect, 403/422 list error states,
      500 startup recovery, offline banner/recovery and bounded upload timeout.
- [x] Canary enablement with an environment/tenant feature flag. Production
      examples default to `ADMIN_V2_ENABLED=false`.
- [ ] Compare frontend and API telemetry for at least one release cycle.
- [ ] Redirect `/admin` to `/admin-v2` only after acceptance.
- [ ] Remove legacy templates only in a later, independently reversible release.

## Performance budget

- Initial application JavaScript: target below 220 kB gzip.
- Route chunks: target below 120 kB gzip each.
- Dashboard API: target p95 below 400 ms on production-sized data.
- Lists use server-side pagination and debounced filters.
- No external CDN is required by Admin v2.
- Every page must expose loading, empty, error and retry states.

## Verification performed locally

- `npm run check` and `npm run build`: clean; initial chunk set ~68 kB gzip
  (vue + query + entry), largest route chunk ~16 kB gzip (AR detail).
- `npm run test`: 5/5 frontend unit tests, including validation, network error
  and upload-timeout messages. Vitest is pinned to `~3.2.7`; 4.1.12 crashed
  before collecting any test in this environment.
- Backend targeted (2026-11-27 hardening/follow-up): 104 passed across the
  playback simulator, scheduler, videos, AR content, admin-v2, analytics, IDOR,
  config and cache suites.
- Backend broad: 601 passed, 4 skipped, exit code 0. `tests/test_marker_service.py`
  is excluded locally because `cv2` is not installed in the isolated interpreter;
  CI installs it from `requirements.txt`. An aiosqlite engine fixture was
  converted to async disposal so its non-daemon connection worker no longer
  keeps pytest alive after the summary.
- `npm run smoke` against a disposable SQLite DB: 10 page snapshots,
  horizontal-overflow assertions at 1440px and 390px, palette/modal
  interactions, analytics period switching and breakdown checks, the full
  AR detail journey (hero, active-badge switching, manual/sequential playback,
  rotation save, calendar, marker validation, photo replacement and mobile
  layout), offline recovery, startup 500 recovery, 401 redirect and 403/422
  list error states. Screenshots land in `artifacts/admin-v2-qa/`.

## Security and rollout hardening (2026-11-26)

- All Admin v2 API routes are gated by `ADMIN_V2_ENABLED`; an optional
  `ADMIN_V2_COMPANY_IDS` allow-list provides a tenant canary while super admins
  retain the rollback/diagnostic path.
- Bootstrap now returns effective permission codes, feature flags and the
  available system modules. Vue route guards and mutation controls consume the
  same permission vocabulary enforced by FastAPI dependencies.
- Existing `admin`, `editor` and `user` roles now map to explicit permissions;
  unknown roles fail closed. Resource ownership checks remain separate and are
  still enforced on the backend.
- Photo and video replacement now require both `content.manage` and verified
  company access, closing the cross-tenant gap recorded by the earlier audit.
- Admin v2 shows a recoverable startup page on API failure, preserves the
  legacy admin link, reports offline state and gives uploads a bounded timeout.
- SQLite is rejected outside the explicit `test`/`testing` environment, so a
  production process cannot silently start on a local database file.
- Every playback-relevant mutation invalidates `manifest:{unique_id}` through
  `app/services/manifest_cache.py`; Redis outages are logged and never roll back
  an otherwise successful admin save.

### Follow-up (2026-11-27)

- [x] Brand token `#00A800` applied to primary buttons, brand mark, progress
      and charts in both themes; indigo hardcodes removed.
- [x] Playback simulator `POST /api/admin-v2/ar-content/{id}/playback-simulate`
      and its UI in the rotation tab; uses the real resolver, never mutates.
- [x] Global calendar `GET /api/admin-v2/calendar/events` with conflict/expiry
      warnings and a Vue workspace; both call `get_active_video`.
- [x] Scheduler fixes: simulated time drives subscription checks, schedule
      windows reject expired videos and resolve deterministically, local RNG,
      cross-content rule videos rejected, null weights tolerated.
- [x] Video library completed: server-side `in_use` filter, usage counts that
      include date rules, guided delete with detach, and real styles.
- [x] PostgreSQL-safe UUID search, fail-closed orphan/tenant checks, public
      media expiry checks, atomic local writes and traversal rejection.
- [x] Analytics events separated (`qr_open`, `manifest_request`,
      `marker_detected`, `video_played`, `view_end`); manifest calls no longer
      create a fresh session per request.
- [x] CI Node version aligned with the container (24).
- [x] Creation success screen with QR PNG/SVG, link copy and AR check; removal
      of selected videos, remembered-context validation, marker re-analysis on
      photo replacement; `time_of_day`/day filters executed by rotation.
- [x] Yandex Disk streaming upload/download with retries, atomic rename and
      Content-Length verification; path traversal rejected.
- [x] Durable media-processing queue: one handler for runtime + recovery,
      atomic conditional claim with lease/heartbeat, DB-level dedupe, bounded
      backoff, continuous worker with graceful shutdown, stuck-job recovery,
      `yadisk://` support and cache invalidation after commit.
- [x] JWT migrated from vulnerable python-jose/ecdsa to PyJWT + cryptography,
      preserving HS256 tokens, cookies, CSRF, 2FA and blacklist.
- [x] Configured IANA timezone drives playback/simulator/calendars; rotation
      state uses optimistic CAS; dynamic rotation responses are never cached.
- [x] Direct legacy handler calls enforce permissions; rotation writes validate
      video ownership; AI generation disabled until a provider exists.
- [x] Playwright critical journey and Docker production smoke added to CI.
- [x] Release fixes: `.env.test` sourced for Playwright migrations/server, QA
      project seeded, UI file uploads in the journey; PGPASSWORD and split
      checks in Docker smoke; atomic idempotent startup seeding; queue lease
      heartbeat/ownership guards; `time_of_day` parity for Viewer; rotation PUT
      validation. CI green status still to be confirmed on GitHub.
- [ ] Resumable/chunked HTTP uploads (deferred: a dropped connection still
      requires re-uploading; existing 100 MB limit and atomic writes remain).
- [x] Browser smoke extended to the video library, calendar and playback
      simulator; full CDP run is green on a disposable database.
- [x] Real-DB acceptance test for the critical cycle (same QR/UUID, new story
      plays after rescheduling).
- [x] Viewer Manifest v1 responses now carry an additive weak `ETag` and
      `Cache-Control: private, max-age=30`, aligned with the Redis TTL; the JSON
      shape is unchanged.
- [x] Clean-clone build verified. Docker's broken `docker-clean` apt hook was
      removed from both Dockerfiles; the Vue stage builds, and the Python apt
      stage is blocked locally only by Docker VM memory.
- [ ] Full production-like acceptance (QR → view → new story → old QR);
      legacy admin stays enabled until then.

## Release checklist

1. `npm ci && npm run check && npm run build` in `admin-frontend/`.
2. Run focused backend tests with the committed test environment.
3. Build the production container and verify `/admin-v2` plus direct deep links.
4. Verify login/2FA returns to `/admin-v2` and logout clears both auth cookies.
5. Run the critical Playwright suite against a disposable database.
6. Deploy with the legacy UI enabled and record the deployed Git SHA.
