# Admin v2 — report of fixes and readiness (2026-11-28)

> 2026-12-03 integration update: see [integration report](INTEGRATION_2026_12_03.md) for the new media migration, manifest/status contracts, observed checks and outstanding gates. Production rollout remains NO-GO; earlier green runs do not certify the integrated PR head. Physical checks are not marked complete.


## Release stabilization acceptance — 2026-12-01

This section supersedes the older CI/readiness observations below. All work is
in [PR #126](https://github.com/fegerV/ARV/pull/126); production was not changed.
Runtime/test candidate: `92c897f063b5e8b3e69608a537fbe53f35fb4a99`.

| Check | Observed result |
| --- | --- |
| Backend and dependency audit | [Passed](https://github.com/fegerV/ARV/actions/runs/46534260240): 637 tests passed; the 7 PostgreSQL tests run separately, and one pre-existing SQLite-only constraint skip remains. |
| PostgreSQL 15 migrations/integration | [Passed](https://github.com/fegerV/ARV/actions/runs/46534260240): empty DB upgrade/downgrade/reapply, all 7 integration tests, populated previous-revision preservation and API schedule creation/editing. No new test skips or disabled constraints. |
| Admin v2 and Playwright | [Passed](https://github.com/fegerV/ARV/actions/runs/46534260244): typecheck, 5 unit tests, production build, runtime dependency audit and complete Chromium journey. |
| Production Docker | [Passed](https://github.com/fegerV/ARV/actions/runs/46534260294): fresh deployment, all media jobs drained, database/media backup and restore, upgrade from `20260914_1400_backup_verification`, preserved data verification. |
| Android | [Passed](https://github.com/fegerV/ARV/actions/runs/46533039759): `testDebugUnitTest`, `lintDebug`, `assembleDebug`, `assembleRelease`, `bundleRelease`, APK `apksigner`, AAB `jarsigner` and bundletool validation. Existing signing secrets were used. This run used `35a002cb011f83453ea404d333e6e4a22874df84`; Android source is identical in the candidate above. |

Android artifacts: [signed APK](https://github.com/fegerV/ARV/actions/runs/46533039759/artifacts/15432484774),
[signed AAB](https://github.com/fegerV/ARV/actions/runs/46533039759/artifacts/15432534811).
Final branch checks and any subsequent artifact builds are linked from the PR.
The shared mobile workflow's iOS runner label was moved from retired `macos-14`
to supported `macos-15` after GitHub cancelled the old runner configuration;
this changes CI infrastructure only, not iOS application code.

The browser journey covers login, real photo/video upload, QR PNG/SVG, Viewer
Manifest, an additional video explicitly enabled for scheduling, a date rule and
the simulator selecting that video with `source=date_rule` and `mutated=false`.
Canonical UUID and normalized `public_url`/`unique_link` remain unchanged.
The creation endpoint still uses its existing `public_link` response contract;
no API fields or legacy-admin templates were removed.

The migration chain and actual PostgreSQL schema confirmed two unused required
legacy columns in `video_schedules`: `schedule_type` and `is_active`. Current
runtime code uses timestamp windows and `status`. Migration
`20261201_1000_nullable_vs_legacy` makes those two legacy columns nullable without
rewriting existing rows. Legacy `start_date`, `end_date`, `days_of_week` and all
their values remain present. The regression test compares every old row field
before/after upgrade and rollback. Downgrade fills only newly introduced NULL
legacy values (`date_range`, and activity derived from `status`) before restoring
NOT NULL. Existing foreign keys and indexes remain in force. Historical nullable
window columns are not tightened, avoiding rejection or rewriting of old data.

Overlapping legacy windows now resolve to the earliest start and then lowest
schedule ID, preserving video selection while returning a deterministic
`schedule_id`. Queue tests flush dependent entities, use distinct videos for
simultaneous live jobs and race independent PostgreSQL sessions through a barrier.

Recovery uses separate restored storage volumes, not the original media volume.
The verifier fetches QR PNG/SVG, marker, photo and video from each recovered
instance and compares their SHA-256 hashes, UUID, public URL and edited schedule.
Relative and absolute media URLs are replayed against the recovered instance.
The production image is pinned to Debian bookworm with PostgreSQL 15 tools so
its dumps can be restored by the supported PostgreSQL 15 container deployment.

Local checks also passed: frontend typecheck/build/5 unit tests and 19 targeted
PostgreSQL/scheduler tests. Full backend and browser acceptance above ran on
GitHub's Linux runners. Local full-suite execution was unavailable with the
installed Python runtimes, and local npm audit could not reach the registry;
both corresponding CI checks passed. This is automated release acceptance,
not an assertion of deployment or physical-device/camera acceptance.

## Scope

Completion pass over the existing Admin v2 workspace. The legacy `/admin`
panel and all server-rendered templates are unchanged and remain the rollback
path. No new product modules (CRM/ERP/billing/roles/AI) were introduced.

## Final stabilization pass (2026-11-28)

Actual local results at the end of this pass:

- Backend suite: **621 passed, 5 skipped** (pytest, committed `.env.test`).
- Vue: `npm run check` ✅, `npm test` 5/5 ✅, `npm run build` ✅.
- Alembic from an empty database → single head
  `20261128_1300_extend_media_jobs` ✅.
- Clean-clone build was verified earlier in the cycle; CDP smoke was green.
- `pip-audit -r requirements.txt --strict` **could not run locally**: pip cannot
  build the pinned NumPy metadata on Python 3.14. CI uses Python 3.11. The
  vulnerable `python-jose`/`ecdsa` pins were removed regardless, so the two
  reported advisories (PYSEC-2026-4298, PYSEC-2026-1325) no longer apply.
- `npm audit --omit=dev` could not reach the registry from this machine; the
  CI job remains enabled and ungated changes were not made.

Changes:

1. **JWT**: HS256 tokens now issued/verified with `PyJWT>=2.15.1`;
   `python-jose` and transitive `ecdsa` removed, `cryptography` pinned
   directly. A fixed python-jose-issued token is used as a regression fixture
   to prove already-issued tokens still verify. Cookie/CSRF/2FA/blacklist and
   expiry behaviour are unchanged.
2. **Creation**: `video_record.id` is assigned by `flush()` before the
   `MediaJob` is enqueued; the bug that broke the create endpoint is fixed and
   covered by a real HTTP upload test (DB + QR + manifest + queue).
3. **Media queue**: one canonical job handler for runtime and recovery;
   conditional-update atomic claim with lease/heartbeat, DB-level dedupe
   (partial unique index), bounded backoff to terminal `dead`, continuous
   worker with graceful shutdown, stuck `processing` recovery, `yadisk://`
   download before ffmpeg, correct `Video.status`/`thumbnail_path`, cache
   invalidation **after** commit, and no duplicate `BackgroundTasks`.
4. **Playback**: configured IANA timezone drives resolver, simulator and both
   calendars; day filters and `time_of_day` share one rotation-day boundary;
   rotation state advances with optimistic compare-and-swap; dynamic rotation
   responses are never cached and rotation advances invalidate the manifest;
   `If-None-Match` never yields 304 on `/manifest` (documented).
5. **Security**: permission checks now run in handler bodies for direct legacy
   calls; rotation writes reject foreign/unknown video IDs; AI generation is
   disabled by default (`AI_PROVIDER_ENABLED=false`) with fail-closed tenant
   checks; internal exception texts no longer reach API clients.
6. **CI**: Playwright critical-journey job added to Admin v2 CI; new Docker
   production build + container smoke workflow (Postgres, Redis, FFmpeg,
   fresh migrations and upgrade of a database copy).

## Release-fix pass (final)

Actual local results:

- Backend suite: **628 passed, 8 skipped** (3 PostgreSQL-only media-queue
  integration tests skip locally without `TEST_DATABASE_URL`).
- `npm run check` ✅, `npm test` 5/5 ✅, `npx playwright test --list` discovers
  the critical journey ✅. Full Playwright and Docker jobs require GitHub
  runners; **their green status has not been observed from this machine**.
- The previously reported GitHub failures are addressed but NOT marked as
  passing here:
  - Playwright: `alembic upgrade head` and the test server now source the
    committed `.env.test` (supplies `SECRET_KEY`); the QA project is seeded
    explicitly; the journey now uploads photo and video through the Vue form
    and reads the QR from the success screen.
  - Docker smoke: `PGPASSWORD=postgres` is passed to `pg_dump`/`createdb`/
    `pg_restore`; checks are split into fresh DB, backup+restore, schema
    upgrade, and preservation of AR object/QR/UUID/video/schedule; login,
    bootstrap and Viewer Manifest are verified beyond `/api/health`.
- Startup seeding is now atomic and idempotent (`ON CONFLICT DO NOTHING` with
  a PostgreSQL advisory lock), never overwrites an existing password, storage
  path or company name; concurrent and idempotency tests added.
- `media_queue` now refreshes a lease heartbeat during ffmpeg, verifies worker
  ownership before any terminal write, refuses to write stale previews when
  the video was deleted/replaced, reclaims exhausted leases as `dead`, makes
  `force=True` idempotent, and rolls back/temp-cleans on errors.
- `rotation_applies()` now always receives the normalized UTC instant, so the
  ordinary Viewer Manifest honours `time_of_day` exactly like the simulator;
  `/manifest` sends `Cache-Control: private, no-store`.
- `PUT /api/rotation/{schedule_id}` applies the same video-ownership validation
  as create/sequence endpoints.

### Technical baseline
- Confirmed `.gitignore` no longer excludes `admin-frontend/src/lib/`; all four
  lib sources are tracked and every frontend import resolves.
- Vue CI workflow aligned to Node 24 (matching the container and `engines`).
- Verified the full Alembic chain applies to an empty database on both SQLite
  and PostgreSQL 15; added and verified a new head revision for analytics
  events. Fixed three fresh-PostgreSQL defects found by that check: timezone-
  aware seed timestamps, dropping a constraint-owned index as a plain index,
  and a CHECK constraint containing a subquery (replaced by a composite FK).
  CI now runs `upgrade head → downgrade -1 → upgrade head` on PostgreSQL.
- `npm run check`, `npm test` (5/5) and `npm run build` are clean; production
  bundle stays well inside the documented budget (~13.3 kB gzip entry chunk).
- Backend broad suite: **608 passed, 5 skipped**, exit code 0.
- Verified a clean clone of the pushed commit: `npm ci`, `npm run check`,
  `npm run build` and the backend suite all succeed.
- Docker: the Vue builder stage completes and produces `static/admin-v2`.
  Removed the broken `docker-clean` apt hook from both Dockerfiles (its
  Post-Invoke failed on this Docker/kernel combination). The Python stage still
  cannot finish locally: apt unpacks compiler packages with `lzma error:
  Cannot allocate memory`, a resource limit of this Docker VM rather than a
  Dockerfile defect.

### Playback, rotation and calendar (items 5–6)
- Added `POST /api/admin-v2/ar-content/{id}/playback-simulate`: arbitrary date
  and IANA timezone, tenant-scoped, read-only, returns source/explanations.
- Added `GET /api/admin-v2/calendar/events`: global scheduled-story calendar
  driven by the same `get_active_video` resolver as the viewer manifest, with
  conflict and expiry warnings. Added a Vue workspace and a simulator panel in
  the AR detail rotation tab.
- Fixed: simulated time now governs subscription checks; schedule windows
  reject expired videos and resolve deterministically; cross-content rule
  videos are rejected; random selection uses a local seeded RNG with null-safe
  weights; duplicate active schedule rows no longer raise.
- The legacy monthly calendar now delegates to the same resolver (local noon
  in the configured timezone), so it agrees with the viewer and simulator.

### AR objects and video library (items 3–4)
- Finished the in-progress list work: table/card modes, UUID/project search,
  status filters, video count, active history, next rotation change, expiry
  and QR quick actions. Fixed PostgreSQL UUID search with a text cast.
- Video library: real styles, server-side `in_use` filter, date-rule usage
  counts, and a delete flow that returns `409` with usage details unless
  `force=true` detaches the video first. Existing QR/UUID/links stay intact.
- Archive action and status filter are wired end to end.
- Creation now ends with an actionable success screen: QR SVG/PNG download,
  absolute public-link copy, "check AR" and "open card" — no need to hunt for
  the QR after saving.
- The creation form can remove selected videos, validates remembered
  company/project IDs against live options, disables the project selector in
  edit mode and defaults an empty subscription term to 30 years.
- Photo replacement re-runs marker quality analysis instead of hard-coding
  `marker_status = ready`; low-quality replacements stay visible in filters.
- `time_of_day`, `day_of_week` and `day_of_month` now actually drive rotation
  selection (local-time boundary and day filters). `cron_expression` remains an
  explicitly labelled reserved field.

### Storage and security (items 1, 7)
- Local writes are now atomic (`.part` + rename) with a byte-count integrity
  check; traversal segments are rejected in both local and Yandex Disk paths.
- Fail-closed tenant checks for orphan videos, the by-UUID content endpoint,
  notification mark-read and public marker/image expiry/status.
- Durable `media_jobs` queue: upload handlers enqueue a thumbnail job; startup
  recovery drains pending/failed jobs with retry limits, updates the Video row
  and invalidates the manifest. Covered by unit tests and a new migration.

### Analytics (item 8)
- Added `ar_analytics_events` with distinct stages (`qr_open`,
  `manifest_request`, `marker_detected`, `video_played`, `view_end`) and
  `POST /api/mobile/events`.
- Manifest requests no longer create a fresh `ARViewSession` per HTTP call, so
  `unique_sessions` reflects client sessions, not API traffic.
- Fixed the broken `GET /api/analytics/company/{id}` alias delegation.

### Acceptance cycle (item 12)
- Added `tests/integration/test_full_cycle.py`: on a real in-memory database it
  creates an object with a QR/UUID, resolves the original video, adds a second
  story plus a date-specific rule, then proves that the same `unique_id` and
  public link resolve the **new** video on the scheduled date while the default
  story still plays outside it. This is the automated counterpart of the
  browser smoke journey.

### Interface (item 9)
- Brand accent `#00A800` is now the single source of truth (`--brand`) in both
  themes; indigo hardcodes were removed and the design-system doc updated.

## Remaining issues (not addressed in this pass)

1. **Docker image build** is blocked locally by the workstation's Docker 18.09
   daemon: `apt-get update` fails in `python:3.11-slim` on its `Post-Invoke`
   hook, and disabling that hook exposes an `lzma: Cannot allocate memory`
   error from the old seccomp profile. The Node 24 frontend stage builds
   successfully inside Docker (`npm ci` + `npm run build`); the Python stage
   failed before any application code was copied. Re-run `docker build` on a
   current daemon. PostgreSQL 15 schema creation was verified separately with
   the repository's Alembic chain. A modern-runner Docker CI job
   (`.github/workflows/docker-smoke.yml`) now builds the production image and
   runs it with PostgreSQL, Redis and FFmpeg, including an upgrade copy test.
2. **Resumable/chunked uploads** are not implemented: a dropped HTTP connection
   still requires re-uploading the file. The durable queue now uses atomic
   claims, leases, DB-level dedupe, bounded retries, continuous processing and
   recovery of stuck `processing` jobs, so an interruption after the upload
   never loses the preview.
3. **Manifest cache freshness**: a weak `ETag` and `Cache-Control: max-age=30`
   were added and match the Redis TTL, but the current Android client does not
   send `If-None-Match` yet and keeps its 1-day disk cache. An already-opened
   app can still show the previous video until the V-Portal update.
4. `cron_expression` is stored and editable but deliberately inert; the UI
   labels it as reserved. Daily/weekly rotation, time-of-day boundaries and
   day filters are executed.
5. Yandex Disk uploads are retried (2 attempts with backoff) and both upload
   and download now stream in 1 MB chunks with atomic rename and a
   Content-Length check. A content hash/Etag comparison is still not stored.
6. Upload progress measures transferred bytes, not server-side transcoding
   time (the 120 s XHR timeout bounds the worst case). It is now aggregated
   across all queued files with a "file X of Y" indicator, and each selected
   video has its own local preview thumbnail. The legacy PATCH video endpoint
   now updates the authoritative `Video` row as well as the legacy AR fields.
7. Public analytics ingest is rate-limited; HMAC-SHA256 signing is implemented
   but opt-in (`ANALYTICS_REQUIRE_SIGNED_EVENTS=false`) until the V-Portal
   update sends `X-ARV-Event-Signature`. The public manifest no longer leaks
   exception internals in 500 responses.
8. Playwright was added to Admin v2 CI (critical journey: login → create →
   QR PNG/SVG → manifest → new story → simulator → old QR/UUID unchanged), but
   the job has not been observed green on GitHub yet. The CDP smoke passes
   end-to-end against a disposable SQLite database: 12 page snapshots,
   palette/modal interactions, analytics checks, the full AR-detail journey
   (including the playback simulator), offline/startup/401/403/422 paths and
   mobile-overflow assertions. Screenshots are written to
   `artifacts/admin-v2-qa/`. The smoke needs a free CDP port; set
   `ARV_QA_DEBUG_PORT` if another Chrome instance already owns `9333`. Three
   harness assumptions were corrected: manual is the initial playback state,
   403/422 checks use distinct query keys, and app/failure waits were lengthened
   for the slow local bootstrap and vue-query retries. ffmpeg and Redis are
   absent locally, so video thumbnails and manifest invalidation only log
   warnings; they do not break the workflow.

## Readiness

Backend is ready for continued V-Portal development: public Viewer Manifest v1,
UUIDs, deep links, QR codes and public URLs are unchanged; new endpoints are
additive and documented in `docs/API.md` and `docs/VIDEO-SCHEDULING.md`.
Do not switch `/admin` to `/admin-v2` or remove legacy templates until the
full browser acceptance journey (create → QR → view → add story → reschedule →
old QR plays new video) has been executed on production-like data.
