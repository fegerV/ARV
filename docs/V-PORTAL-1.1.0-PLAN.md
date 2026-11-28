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
| 2 | Unified offline repository + full file downloads | Foundation done: `DownloadState`, `OfflineFileStore`, `FullFileDownloader`, `SavedCodeStore` + JVM tests. Repository coordinator and Hilt wiring pending |
| 3 | Offline playback from local files | Pending: `VPortalActivity.buildVideoMediaSource` local branch |
| 4 | Real download progress UI (StateFlow) | Pending |
| 5 | "My Codes" screen | Pending: data layer done, UI pending |
| 6 | Floating mode + audio button | Pending (see defects in report) |
| 7 | ARCore compatibility analytics | Pending |
| 8 | Backend device-diagnostics endpoint + Admin v2 section | Pending |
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
