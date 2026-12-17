# ARV / Admin v2 / V-Portal integration — 2026-12-03

Status: **NO-GO for production rollout**. PR: https://github.com/fegerV/ARV/pull/127.
This report supplements, rather than replaces, the earlier release acceptance.
Production was not modified. No physical-device acceptance is claimed.

## Integrated base

Branch `integration/arv-vportal-operations` starts at main
`b8d75403bd38ddaaf983c39dd2a0397837648bdc` (PR #126) and merges
`77aab34547a78fbf48ba931555783f9996db0aa2` from V-Portal acceptance.
`develop` at `20ea8b1e019ceb0d89c00242b2bbc1c12363449f` is included.
The integration did not replace newer backend files with older Android-branch files.
The publisher confirmed RuStore still has 1.0.6: retain 1.1.1 / versionCode 8,
applicationId `ru.neuroimagen.arviewer` and the existing signing key.

Implementation commits: `4400aef` (Android), `708c6d4` (backend contracts),
`77fc165` (device analytics), `3a84974` (recoverable upload UI).
Subsequent CI corrections are separate commits in the same PR.
Do not treat a run on an earlier SHA as acceptance of a later SHA.

## Implemented contracts

- Manifest v1 remains v1. `ready` and `active` are playable; all other statuses
  fail closed. Content and video/offline deadlines still apply. Unknown status
  is not displayed as subscription expiry.
- Normal saved opening checks the network with an eight-second deadline.
  Explicit offline opening does not require a network request. A network failure
  can use a verified valid package; a typed `/check` restriction revokes it.
  A raw HTTP 403/404 alone is not proof that the object was deleted.
- `marker_revision` / `video_revision` now use persisted SHA-256 values, also
  exposed as checksums with byte sizes. Statistics, title changes and scheduling
  do not change them. Unknown legacy identity remains null, not an invented
  revision. No file hashing/download is performed by manifest reads.
- Android compares video ID and nonempty revision/checksum, rejects conflicting
  size/checksum, and reuses verified components separately. Two null revisions
  are not equality. A refreshed download URL must identify the same component.
- `GET .../manifest?observe=true` reads without recording a view, advancing
  sequential rotation or caching the observation. Existing default manifest
  semantics remain compatible. Android forced refresh/URL renewal uses observe.
- `next_change_at` is the earliest potential time boundary: active window,
  video/content expiry, or local midnight for date/daily/weekly rules. It is a
  conservative re-evaluation boundary, not a promise that the selected video
  changes then. Manual and per-view changes cannot be predicted; normal opening
  must still refresh. Redis entries cannot outlive these boundaries.
- Optional Redis access has bounded connection/read timeouts.
- Successful creation immediately exposes ID, UUID/public link and QR. Additional
  videos are sent separately and retain per-file status and retry keys across
  a page reload in sessionStorage. Files must be reselected after reload.
- Extra-video POST supports `Idempotency-Key` for one file, 16–64 safe characters.
  Authorization precedes lookup; a content row lock and unique
  `(ar_content_id, upload_key)` prevent duplicate publication. Reuse a key only
  for the same operation. Existing uploads without keys remain supported.
- Upload UI reports actual XMLHttpRequest bytes for the current request rather
  than distributing total progress equally across differently sized requests.
- Device compatibility is global super-admin-only data. SQL selects the latest
  arcore_check per installation, with ID as tie-breaker. Historical event counts
  are separate. Support percentage excludes unknown states and exposes its
  denominator. API filters: app_version, android_version, device_model, days.

## Migration and backfill

`20261203_1000_media_identity` adds nullable AR marker checksum/size and Video
checksum/upload_key, plus `uq_video_upload_key`. Existing media, IDs, URLs,
schedules and users are preserved. No startup remote scan is introduced.

After backup and deployment to an authorized environment:

```sh
alembic upgrade head
python -m scripts.backfill_media_identity --limit 25
# Explicitly opt in to bounded remote reads, using the configured company provider:
python -m scripts.backfill_media_identity --limit 25 --include-yandex
```

Each invocation examines at most the limit. Missing/unreadable media is not
deleted. Review skipped IDs before repeating; an early unreadable row can recur
in later batches. Hash calculation rejects files modified during the read and
updates only a still-missing hash at the same stored path. Prefer a maintenance
window for backfill when replacing legacy files in place.

Application rollback: stop new workers, restore the previously accepted image/
code and restart using the same media/database. Leave additive columns in place
when possible. A schema downgrade removes only the newly introduced metadata;
it also removes retry deduplication, so stop uploads first. Never restore the DB
without its corresponding independently verified media backup.

## Observed verification

- Local Python 3.11 full suite: 635 passed, 13 skipped. PostgreSQL-specific tests
  are also exercised separately rather than interpreting their skips as passes.
- Disposable PostgreSQL 18, port 55439: 8 integration tests passed, including
  queue claims, legacy schedules and DST-aware next-boundary calculation.
  Upgrade, downgrade to previous revision and re-upgrade completed; current head
  confirmed as `20261203_1000_media_identity`.
- Local Android: `testDebugUnitTest lintDebug` passed after integration changes.
- Vue typecheck/production build and existing five unit tests passed.
- Real Chrome journey passed against disposable SQLite/storage: create, QR,
  manifest, additional story, schedule, simulation, unchanged original URL.
- Lost-response test committed the extra video on the real backend, returned a
  simulated 503, reloaded the UI and retried. Exactly one AR object and two videos
  remained. The 360 px overflow found by this test was fixed and rechecked.
- TLS chain/hostname verification succeeded for `ar.neuroimagen.ru`;
  certificate validity: 2026-12-01 09:13:10 UTC to 2027-03-01 09:13:09 UTC.
  DNS resolved to 192.144.12.68. Renewal configuration was not inspected.
- Local Docker daemon unavailable. CI is required for Docker/backup acceptance.
- First CI backend passed at `3a849747d18d1b605458134a10b563be42885bc5`:
  https://github.com/fegerV/ARV/actions/runs/47146428761.
  First Docker/UI failures were investigated and corrected; Android dependency
  resolution failed before compilation. These failed runs are not acceptance.

Local logs/screenshots are under `artifacts/integration-*`. Final workflow results
must be read from the exact PR head, including the signed Android workflow.

## Continuation: offline limits and create idempotency

Three further commits on the same branch, each verified locally before commit:

| Commit | Scope |
| --- | --- |
| `88f04d5` | free-space preflight, playback leases, bounded generation retention |
| `77d5f35` | idempotent AR object creation (server + admin form) |
| `d226ebb` | Android storage screen and safe cache cleanup |
| `cba81aa` | keep `manifest.json.old` when cleanup runs before a download |
| `f98d74a`, `dfb45d3` | documentation and TLS re-check |
| `b80ac38` | Docker smoke asserts the schema is at the current head |

New contracts:

- `POST /api/companies/{company}/projects/{project}/ar-content` and the
  hierarchical create route accept an optional `Idempotency-Key`
  (16–64 characters `[A-Za-z0-9_-]`). A repeated request returns the object the
  first attempt created — same `id`, `unique_id`, public link and QR — with
  `photo_analysis: null`. An invalid key is rejected with 400 before any file
  work. Requests without a key behave exactly as before.
- Manifest v1 is unchanged by these commits.
- Migration `20261203_1100_creation_idempotency` adds a nullable
  `ar_content.creation_key` and the unique index
  `uq_ar_content_company_creation_key` on `(company_id, creation_key)`.
  Existing rows keep `NULL`, so they are unaffected.

Verification performed locally on this machine:

- Android `testDebugUnitTest`: 76 tests, 0 failures, including 10 new tests for
  space shortage, lease protection, legacy-package safety, manifest-backup
  safety, lease refcounting and storage accounting. `lintDebug` clean.
- Backend: `tests/test_creation_idempotency.py` (8 tests),
  `test_ar_content_api`, `test_ar_content_utils`, `test_migrations`,
  `test_media_queue`, `test_manifest_cache` — 36 tests, 0 failures. The full
  suite excluding the OpenCV-dependent module: 639 passed, 12 skipped, 2 failed
  — both failures are `test_create_upload_http.py`, which cannot import `cv2`
  on this workstation (the pre-existing test fails identically).
- Migration chain on a disposable SQLite database: upgrade → downgrade →
  upgrade ends at `20261203_1100_creation_idempotency (head)`.
- Admin v2: `npm run check` clean, 5 unit tests pass, production build succeeds.
- Not run locally: the HTTP create/upload round trip in
  `tests/integration/test_create_upload_http.py` (no OpenCV), the emulator
  instrumentation test for visible download progress, and any PostgreSQL-backed
  Android test.

CI on `b80ac38` — all four workflows green:

- Backend (tests, lint): https://github.com/fegerV/ARV/actions/runs/47157682035
  (`test`, `lint`, `postgres-migrations`, `dependency-audit`).
- Admin v2 (Vue): https://github.com/fegerV/ARV/actions/runs/47157681936
  (`build`, `e2e`).
- Docker production smoke: https://github.com/fegerV/ARV/actions/runs/47157681938
  (fresh deployment, media queue drain, backup/restore, upgrade from a previous
  schema with data preserved).
- Build Mobile: https://github.com/fegerV/ARV/actions/runs/47157682019
  (`Android (APK)` including signed release APK/AAB and signature verification,
  and `iOS (Simulator)`).

An earlier run cancelled `iOS (Simulator)` at exactly 15 minutes and turned the
workflow red; it did not reproduce on `b80ac38`, and no timeout setting in
`build-mobile.yml` explains it. Emulator acceptance and signed-upgrade
acceptance are `workflow_dispatch` jobs and were not run for this commit.

## Admin v2 button/UX audit

Every Admin v2 route was opened in a real browser (Chrome via Playwright)
against a disposable SQLite backend, and every safe control was clicked:
`e2e/admin-ui-walkthrough.spec.ts` covers 14 routes, all 11 sidebar links, the
theme toggle, the user menu (outside click and Escape), the command palette,
the content list view switch/sorting/filter chips, the calendar range check,
settings dirty-section confirmation, notification tabs and all three content
detail tabs. The test fails on uncaught exceptions, console errors and 5xx
responses; it ignores destructive buttons (delete/archive/create) on purpose.
It passed with zero runtime problems.

Confirmed defects and fixes:

- Content list showed `Проект #id` for every row unless a company filter was
  set. The project-options request was scoped to the selected company; it now
  fetches tenant-wide options once and filters the dropdown locally.
- `Календарь историй`: `contentId` was dead state and an inverted date range
  silently did nothing. Both were removed/fixed with a visible error, and the
  card now shows a loading state instead of an empty rectangle.
- `RotationPanel` copy: "Плав" → "План".
- `Удалить` on the content hero and `Создать первую` on the backups page had no
  busy guard; both are disabled while the corresponding mutation runs.
- Settings dropped edits silently when switching sections; the section nav now
  warns before discarding changes and marks other dirty sections with a dot.
- The user menu stayed open after clicking elsewhere. It now closes on an
  outside click, Escape or route change, and exposes `aria-expanded`/`menu`.
- `Создать ещё` kept the previous customer's name/phone/email; customer fields
  are now cleared so personal data cannot leak into the next order.
- Upload progress jumped backwards between files; the displayed figure now
  includes completed files (`uploadTotal`/`uploadDone` were dead state).
- Header buttons stacked into two rows on long titles, the sidebar's active
  item could be clipped on short windows, and the hero order number wrapped in
  the middle of the token. Layout rules now keep actions on one row and scroll
  the active nav item into view.
- `InfoPanel` printed the raw status (`ready`); it now uses the same localized
  `StatusBadge` as the rest of the admin.
- `ARContentWithLinks` required `qr_code_url`, `photo_url` and `video_url` to be
  strings although the columns are nullable. A row with any missing URL made
  `/api/ar-content/{id}` return 500 (reproduced locally). The schema now accepts
  nulls and a regression test pins it.

Not implemented (would be new features, not defects): Yandex Disk
setup/OAuth/diagnostics in Admin v2, per-item storage quota/units, and an
inline settings/backup retention editor. These remain product gaps from the
brief rather than broken controls.

Local verification: `npm run check`, `npm run test` (5 passing), `npm run build`,
and `bash scripts/run_tests.sh tests/test_ar_content_api.py` (13 passing). The
two existing Playwright journey specs still cannot complete locally because
this Python environment has no `cv2` and no `ffprobe`; both are CI-only.

## How media previews are produced and stored

Verified on a disposable backend with real uploads; this is the intended
pipeline, not a design proposal.

**Marker / portrait**

- The original is saved under `STORAGE_BASE_PATH` as
  `<project-slug>/<order-folder>/photo.png` (on the QA server the base path is
  `storage/content`, in production it is the mounted storage root).
- `ThumbnailService.generate_image_thumbnail()` writes three proportional WebP
  files **into the same order folder**: `thumbnail_small.webp` (150×112),
  `thumbnail.webp` (320×240, the main one stored in `ar_content.thumbnail_url`)
  and `thumbnail_large.webp` (640×480). Nothing is cropped server-side.
- `build_public_url()` maps an absolute file path to
  `/storage/<relative-path>`; FastAPI mounts `/storage` from
  `STORAGE_BASE_PATH` in `app/main.py`. Regenerating media or replacing a photo
  regenerates all three files and updates `thumbnail_url`.
- The QR PNG is `qr_code.png` in the same folder (`generate_qr_code()`), with
  the printable label baked in. The SVG variant is generated on demand by
  `/api/ar-content/{id}/qr-code.svg`. The QR encodes the permanent `/view/{uuid}`
  link, so replacing media never changes it.

**Video**

- Uploading a video enqueues a `MediaJob` (`enqueue_thumbnail`). The worker runs
  `ThumbnailService.generate_video_thumbnail()`: ffmpeg extracts a frame at
  1 s, then three WebP sizes are written to
  `STORAGE_BASE_PATH/thumbnails/video_<id>_thumb_{small,medium,large}.webp`
  and served from `/storage/thumbnails/...`. `Video.preview_url` and
  `Video.thumbnail_path` are set from the medium variant; the job is idempotent
  and `force=True` regeneration does not start a competing ffmpeg process.
- `preview_url` must stay **NULL until that job succeeds**. The admin and
  Manifest v1 both treat it as an image URL; writing the `.mp4` URL there (the
  old behaviour on create, extra-video upload and replacement) produced broken
  images and an invalid manifest thumbnail. Fixed in
  `ar_content.py`/`videos.py`; `tests/integration/test_create_upload_http.py`
  now pins the empty state before the worker runs.
- ffmpeg/ffprobe are required for these frames. If they are missing, the job
  fails, the video status becomes `failed`, but the video remains playable and
  the UI shows its icon fallback instead of a broken image.

**Where the admin shows what**

| Screen | Source |
| --- | --- |
| Dashboard, content list/table, analytics, hero | `thumbnail_url || photo_url` |
| AR marker panel | `marker_url || photo_url` |
| Video library and video rows | `preview_url || icon` |
| Links panel | `qr_code_url` (PNG) + `/api/ar-content/{id}/qr-code.svg` |
| Creation form | `URL.createObjectURL(file)`, revoked on change/unmount |

A failed image load (deleted file, stale URL) now swaps in a neutral SVG
placeholder via `onPreviewError` instead of the browser's broken-image glyph.

## Admin v2 roles, tenants and destructive controls

A disposable SQLite QA database was seeded with two companies, three roles
(`admin`, `editor`, `user`) in each tenant, a super admin and a company-less
account. All checks ran against the real SPA and API, not mocks.

**Read/authorization matrix (HTTP):** a tenant user could not read another
tenant's AR content, project list, videos, rotation or calendar — the API
returned 403/404, and command-palette search, options and analytics contained
only the caller's own rows. A company-less account received empty admin-v2
aggregates and 403 on resource endpoints. `user` could not create content or
projects; `editor` could not create companies or change settings; backup and
settings endpoints remained super-admin-only. Cross-tenant writes (photo,
rotation, video upload, project update, company delete) were all refused.

**Browser matrix:** `e2e/admin-role-matrix.spec.ts` verifies the visible
controls and router guards for `user`, `editor` and a tenant `admin`:
read-only users see no create/edit/delete buttons and are redirected away from
manage-only and super-admin pages; editors get content/project controls but no
company/settings controls; a tenant admin sees only their own company.

**Destructive controls:** `e2e/admin-destructive.spec.ts` clicks archive/delete
for projects, companies, stories, videos, rotation schedules and notifications,
checking the API state afterwards. Two defects were found and fixed:

- A slow DELETE let a second click submit a second request (two `DELETE
  /api/companies/4` calls were observed). Delete buttons on companies, projects
  and notifications are now disabled while their mutation is pending.
- Deleting the active video from the story detail page returned 409 forever
  because the SPA omitted `force=true`, unlike the video library. The detail
  action now detaches the video safely, as the library does.
- The archived status printed a raw `archived` token; `StatusBadge` now has
  localized `archived`/`revoked`/`expired`/`draft` labels and matching styles.

Verification: `admin-ui-walkthrough` (1), `admin-role-matrix` (3) and
`admin-destructive` (4) e2e tests are green; `npm run check`, `npm run test`
(5) and `npm run build` are green. Backup creation/restore was deliberately
not triggered because it touches real storage; Yandex Disk OAuth and physical
acceptance remain out of scope for this local pass.

## Outstanding gates from the full brief

The work above is not completion of every item in the brief:

- Initial create-request response loss is now covered by `Idempotency-Key`
  (`77d5f35`). Partial-edit recovery (photo replacement and additional videos
  inside an existing object) still has no equivalent key. Editing the form
  between a lost response and the retry changes the client fingerprint, which
  starts a new key and can still duplicate the object; the retry must use the
  same form and the same files.
- ~~Active-session file leases, bounded generation retention and a free-space
  preflight~~ — implemented in `88f04d5` with unit coverage; the simultaneous
  update/playback scenario is covered at unit level only, not on a device.
- A slow MockWebServer instrumentation test proving visible changing download
  progress, and Android tests consuming live PostgreSQL-backed manifests, remain.
- ~~Storage management UX~~ — a storage screen with sizes and safe cache cleanup
  exists (`d226ebb`); per-code deletion was already available and now respects
  a playback lease.
- Remaining admin card/table fields, analytics transition UI and processing
  retry UX still require a requirement-by-requirement review.
- All requested Android sizes/font scales, real ARCore tracking/floating/audio/
  recording and 1.0.6 data migration require further acceptance. Existing 1.1.0
  upgrade automation does not establish 1.0.6 physical upgrade acceptance.
- Live Yandex OAuth/token renewal, byte ranges and media replacement acceptance
  have not been performed using an authorized test organization.
- Final-SHA green CI is achieved on `b80ac38`, but the `workflow_dispatch`
  emulator acceptance and signed-upgrade acceptance jobs, Docker restore media
  hashes and all physical checks remain required before changing the NO-GO
  verdict.

## Deployment decision

Keep legacy `/admin` and current production unchanged. On an authorized staging
environment, take DB/media backups, migrate, start the application and media
worker, test old QR and new content, exercise ready/active/revoked/expired cases,
then test offline refresh and restore actual fetched media bytes. Only after the
outstanding gates and a separate production authorization may rollout proceed.

For TLS diagnostics use DNS lookup, `curl -v https://ar.neuroimagen.ru/api/health`
and `openssl s_client -connect ar.neuroimagen.ru:443 -servername ar.neuroimagen.ru
-verify_return_error`. Inspect renewal using the actual deployment's timer/container
and test renewal in staging before reloading nginx. Do not disable verification.

---

## Final stabilization — 2026-12-17 (PR #127, SHA `454559d`)

### Verified in this session (local, non-production)

- Backend: `667 passed, 12 skipped` (Python 3.11, `.env.test`); media, idempotency,
  security, scheduling, manifest, backfill and PostgreSQL migration/integration tests.
- Admin v2: `vue-tsc -b` and `vite build` pass; bundle in `static/admin-v2`.
- Media: atomic staged upload keeps the old file until commit; idempotent create/replace;
  backfill reports processed/updated/skipped/errors and skips broken files.
- Storage: tenant media only via signed `/storage/...` URLs; Nginx `auth_request` gate
  retained; unsigned legacy links rejected.

### Not verified here (needs device or server)

- Android 1.0.6/1.1.0 → 1.1.1 upgrade, offline, uploads, network/memory, large font.
- iOS build and install.
- PostgreSQL restore drill with SHA-256 check and old QR codes.
- Docker smoke; Nginx TLS/CSRF/access checks.
- Playwright browser E2E (run in CI on Linux).

### GO/NO-GO

Status remains **NO-GO for production rollout** until the physical/server checks
above are completed and recorded. No production deploy or PR merge was performed.
