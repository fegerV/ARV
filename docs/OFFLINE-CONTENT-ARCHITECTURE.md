# Offline content architecture (V-Portal 1.1.0)

> 2026-12-03 integration update: see [integration report](INTEGRATION_2026_12_03.md) for the new media migration, manifest/status contracts, observed checks and outstanding gates. Production rollout remains NO-GO; earlier green runs do not certify the integrated PR head. Physical checks are not marked complete.


## Principles

- One persistent package per AR object under `filesDir/offline/<key>/`.
  `cacheDir` (including the Media3 fragment cache) is **not** offline content.
- Cache/media keys are derived from the object UUID and a **file revision**,
  never from a signed URL or only `unique_id + video.id` (a video can be
  replaced while keeping its ID).
- A package becomes `READY` only after marker, preview and the **whole** video
  file are downloaded and verified. A partial Media3 cache is never `READY`.
- Physical media lives on disk; the small JSON index in `saved_codes.json`
  holds metadata. Room can replace the index later without changing file layout.

## Layout

```
filesDir/offline/
  <sha256(unique_id)[0:32]>/
    manifest.json
    marker_<revision>.bin
    preview_<revision>.webp
    video_<revision>.mp4
    video_<revision>.mp4.part     # only while downloading
  saved_codes.json
```

`revision` is hashed before it is used in a filename, so server-controlled text
can never escape the package directory.

## Download state machine

`QUEUED → DOWNLOADING → READY`, or `FAILED` / `EXPIRED`.

`DownloadProgress` carries bytes received, optional total, current stage and an
optional error. `percent` is computed from real bytes; when the size is unknown
the UI must use indeterminate progress plus a byte counter. No timer-based fake
percentages.

`FullFileDownloader` guarantees:

- streaming writes in 64 KiB chunks (no full video in memory);
- `.part` file and atomic rename only after verification;
- `Content-Length`/size and optional SHA-256 checksum checks;
- HTTP Range resume from the existing `.part` length, with a clean restart when
  the server ignores the Range request;
- cancellation via a predicate checked between chunks;
- bounded retries with backoff and a one-time signed-URL refresh on 403.

## Freshness policy

1. Local package exists → open it immediately.
2. If the server is reachable, refresh the manifest in the background.
3. Unchanged revisions → keep local files.
4. Changed revisions → download only changed components into new filenames;
   publish them atomically; delete the previous version only afterwards.
5. Network error → keep using the last READY package.
6. Server-confirmed expiry/deactivation → stop offline playback; do not bypass
   the restriction with cache. `forceRefresh` from a QR scan must not block
   offline viewing.
7. No local package → show a typed error and offer a retry.

`offline_valid_until` is the earlier of content expiry and video subscription
expiry. Without a network connection the app cannot learn about newly imposed
server restrictions; that limitation is documented for users.

## Playback

`VPortalActivity.buildVideoMediaSource` must choose a local `file://` MediaItem
when the package is READY, otherwise the existing network/Media3-cache path.
Both players (AR and floating) use the same source. The Media3 cache remains a
network acceleration only.

## Storage limits and cleanup

- **Free-space preflight.** Before writing anything, `ensureReady` sums the
  bytes still missing (declared size minus an existing `.part`) and requires an
  extra 8 MB reserve. If the volume is too small it fails with `no_space` and
  the UI shows required/available megabytes. The previously published package
  is left intact and stays playable.
- **Playback leases.** `VPortalActivity` acquires a `PlaybackLeases` lease for
  the generation it plays and releases it in `onDestroy`. Cleanup skips leased
  generations, so an update triggered while a story is open never removes the
  files under the player. Leases are in-process only.
- **Bounded retention.** Leftover generations and staging files are collected
  at the start of every preparation, so an interrupted download cannot grow the
  package directory without bound. A legacy package that has no generation yet
  is never swept before a replacement is published.
- **Cache vs. content.** `StorageUsageReporter` reports saved codes, offline
  package bytes and cache bytes separately. "Clear cache" removes only
  manifest/marker caches; downloaded packages are removed per code by an
  explicit action that keeps the preview. Media3's `video_cache` is an LRU
  owned by the player and is reported but never deleted from the UI.

## Open items (not yet implemented)

- Instrumentation test with a slow MockWebServer proving the progress bar is
  visible and changing during a real download (emulator/CI only).
- Android tests consuming manifests from a live PostgreSQL backend rather than
  fixtures.
- Physical-device verification: real ARCore tracking, floating playback, audio,
  recording, 1.0.6 upgrade and airplane mode.
