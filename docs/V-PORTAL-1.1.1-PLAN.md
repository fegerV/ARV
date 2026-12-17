# V-Portal 1.1.1 — release plan (Android)

> 2026-12-03 integration update: see [integration report](INTEGRATION_2026_12_03.md) for the new media migration, manifest/status contracts, observed checks and outstanding gates. Production rollout remains NO-GO; earlier green runs do not certify the integrated PR head. Physical checks are not marked complete.


Version `1.1.1`, `versionCode = 8`, `applicationId = ru.neuroimagen.arviewer`
unchanged. The release key, QR/UUID format, deep links, Viewer Manifest v1 and
all saved user data remain compatible with 1.1.0. No backend change is required.

## Scope

1. **"Мои коды" gallery** — `RecyclerView` + `ListAdapter` + `DiffUtil` +
   `GridLayoutManager`, a separate card layout, 2 columns on phones (1 below
   320 dp, 3–4 on tablets), no programmatic card construction. `MaterialToolbar`
   with back arrow, compact search, filters All/Offline/Favorites, an empty
   state with a Scan QR action, a favourite indicator and a three-dot
   `BottomSheetDialog` menu. All destructive actions require confirmation.
2. **Marker previews** — `MarkerPreviewGenerator` decodes a *local* marker
   bounds-first with sampling, applies EXIF orientation, caps the long side at
   480 px, encodes WebP at quality 80 and publishes atomically. Existing 1.1.0
   records are backfilled once at startup. A preview is refreshed only after a
   new marker has been committed and verified. Removing downloaded files keeps
   the code, its name, the manifest and the preview.
3. **Canonical links / QR** — `PublicLinks` always produces
   `https://ar.neuroimagen.ru/view/{uuid}`. `showCode` renders a real QR bitmap
   on-device (ZXing); sharing sends the full URL, never a relative path.
4. **One preparation flow** — `MainViewModel.prepare()` is the single entry
   point for QR scan, public link, saved code, retry and update. Navigation is
   emitted only after `OfflineContentRepository.ensureReady()` returns a
   verified package, or after a verified offline fallback. A generation counter
   plus a navigation token discard late responses and prevent double navigation.
5. **Safe package publication** — `OfflineFileStore` keeps a persistent
   `manifest.json`, revision-keyed files and a staging area. `force=true`
   downloads to staging and only swaps files after size/checksum verification,
   then writes the manifest last. READY is derived from `OfflineFileStore.matches`
   for both files, never from `exists()`. Failed refresh falls back to the last
   verified, unexpired package; server-confirmed expiry/deactivation is never
   bypassed. Cancel/back sets a cancellation flag and stops coroutines; nothing
   is published after cancellation.
6. **Real progress** — `DownloadProgress` carries per-file bytes for marker and
   video, a combined total and a combined percentage (`null` → indeterminate).
   `MainViewModel` is the only StateFlow collector; the Activity renders one
   state stream. No timer-based percentages.
7. **Error screen** — back, Retry, My codes, Home and "Смотреть офлайн" (only
   when a verified local package exists). System Back cancels the preparation.
8. **Recording quality** — explicit text modes `HD / 30 FPS`,
   `FHD / 30 FPS`, `FHD / 60 FPS`; a compact 48 dp popup offers only modes the
   device supports, persists the choice and is disabled while recording. No
   purple/grey popup styling.

## Verification gates (must all be green)

- `./gradlew testDebugUnitTest lintDebug --no-daemon`
- `./gradlew assembleDebug --no-daemon`
- `./gradlew assembleRelease bundleRelease --no-daemon`
- signed APK and AAB verified with `jarsigner`/`bundletool` in CI
- JVM tests cover cancellation, late responses, atomic publication, combined
  progress, validity and the ViewModel state machine

A successful build is **not** UI acceptance. Run
`docs/VPORTAL_111_PHYSICAL_TEST.md` on a real phone before sign-off.

## Known external blocker

The TLS certificate for `ar.neuroimagen.ru` was observed expired
(`notAfter 2026-11-30T12:14:07Z`) while this plan was written. Re-checked on
2026-12-03: the chain and hostname verify, and the certificate is valid from
2026-12-01 09:13:10 UTC to 2027-03-01 09:13:09 UTC, so the host was renewed.
Automatic renewal was not inspected and must be confirmed on the deployment
before the next expiry. Do not disable TLS verification in the app or on the
server to work around an expiry.

## Offline limits (added after this plan)

Free-space preflight, playback leases and bounded generation retention are
described in `docs/OFFLINE-CONTENT-ARCHITECTURE.md`. A storage screen in
"My codes" shows code count, offline size, cache size and the largest stories,
and clears only regenerable caches.
