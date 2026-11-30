# V-Portal 1.1.0 — release plan (Android)

Version: `1.1.0` (`versionCode = 7`), `applicationId = ru.neuroimagen.arviewer`
unchanged. iOS is out of scope for this release. Legacy `/admin` remains the
rollback path for the backend.

## Goal

A user scans a QR while online, waits for a **complete** AR package to be stored
in app-specific persistent storage, then opens the saved code in airplane mode
and plays the story with sound. No network request is required for playback.

## Stages and current status

| Stage | Scope | Status |
|---|---|---|
| 1 | Safe typed error messages, no URLs/IPs/codes in UI, log redaction | Done (commit `a5981e6`) |
| 2 | Unified offline repository + full file downloads | Done: `DownloadState`, `OfflineFileStore`, `FullFileDownloader`, `SavedCodeStore`, `OfflineContentRepository` + Hilt + JVM tests |
| 3 | Offline playback from local files | Done: Activity uses a verified local file for video, ViewModel uses a local marker |
| 4 | Real download progress UI (StateFlow) | Done: horizontal bar, percent/MB, indeterminate fallback; no fake timer |
| 5 | "My Codes" screen | Done in code: list, filters, search, open/download/update/rename/share/favorite/delete; physical test pending |
| 6 | Floating mode + audio button | Done in code (single-audio-state, debounce, audio button, adaptive bar); physical-device test pending |
| 7 | ARCore compatibility analytics | Done in code: non-intrusive check, local event queue, WorkManager upload; client-device test pending |
| 15 | Additional analytics events | Done: `event_id` idempotency on `/api/mobile/events`, expanded event types, Android queue + WorkManager, emission for scan/download/playback/marker/floating/recording events |
| 8 | Backend device-diagnostics endpoint + Admin v2 section | Backend done: `POST /api/analytics/mobile/device-diagnostics`, dedupe by event_id, bounded Pydantic payload, rate limit, Admin v2 "Совместимость устройств" subsection. Android client sender/WorkManager queue pending |
| 9 | Regression + physical-device tests | Pending (emulator is not proof of AR tracking) |
| 10 | Signed AAB for RuStore | Pending: same signing key, no data loss from 1.0.6 |

## Compatibility rules

- QR codes, UUIDs, deep links and Viewer Manifest v1 are unchanged. New manifest
  fields are optional: `marker_revision`, `video_revision`, `marker_size_bytes`,
  `video_size_bytes`, `marker_checksum`, `video_checksum`, `next_change_at`,
  `offline_valid_until`.
- Old app versions ignore the new fields.
- `SECRET_KEY` is never shipped in the APK.
- Existing SharedPreferences keys and `filesDir` layout must survive an
  in-place update from 1.0.6.

## Definition of done for offline mode

Not declared complete on a successful build. It requires a physical-device run:
scan QR on Wi-Fi → wait for 100% → code appears in "My Codes" → airplane mode →
reopen app → open saved code → recognize physical marker → video with sound →
camera away → floating mode + audio button → back to marker → resume → repeat
after phone reboot.

See `docs/OFFLINE-CONTENT-ARCHITECTURE.md` for storage/versioning semantics.
Deployment steps: `docs/SERVER_DEPLOY_CHECKLIST.md`. Physical acceptance:
`docs/VPORTAL_110_PHYSICAL_TEST.md`.
