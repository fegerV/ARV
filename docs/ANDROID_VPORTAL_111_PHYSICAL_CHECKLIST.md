# Android V-Portal 1.1.1 — physical device test checklist

Build: signed release APK/AAB, `versionName 1.1.1`, `versionCode 8`,
`applicationId ru.neuroimagen.arviewer`, same signing key as 1.1.0.
Record device model, Android version, ARCore version and build SHA for every run.

## Upgrade (do not wipe data)

- [ ] Upgrade from 1.0.6: app launches, saved codes, favourites, previews and
      downloaded videos survive.
- [ ] Upgrade from 1.1.0: same preservation; no re-download triggered for
      already verified packages.
- [ ] `applicationId`, QR format and signing key unchanged (verify in build
      metadata).

## Offline mode

- [ ] Airplane mode: saved code opens, marker is recognised, video plays with
      sound.
- [ ] Explicit offline open needs no network request.
- [ ] Network failure with a verified package still allows offline open.
- [ ] Typed `/check` restriction revokes an offline package.
- [ ] Corrupt a local file: status leaves "Ready offline"; re-download repairs it.

## Upload and download

- [ ] Cancel during download stops work; a late network response never opens AR.
- [ ] System Back during download stops work.
- [ ] Progress shows real stages and combined MB/% (indeterminate when total
      unknown).
- [ ] Retry and Update reopen the same progress screen.
- [ ] AR opens only after the package is complete.

## Network and resources

- [ ] Switch Wi-Fi ↔ mobile data mid-download: download resumes or fails cleanly
      with a retry option.
- [ ] Low-memory / backgrounding during download does not corrupt the package.
- [ ] Corrupted download file is detected and rejected (no partial publish).

## Schedule and AR stories

- [ ] Schedule page loads and reflects current active story.
- [ ] AR story update refreshes content without breaking old QR codes.
- [ ] Manual and per-view changes still require a normal refresh.

## Small screens and accessibility

- [ ] 320 dp: one readable column, no clipping.
- [ ] 360 / 393 / 412 dp: layout stable.
- [ ] Largest system font and display size: no overlap, all touch targets ≥ 48 dp.
- [ ] Status bar, navigation bar, cutout and keyboard do not overlap content.

## Sign-off

Attach device, build SHA, date and screenshots to the release ticket.
Mark NO-GO until every box is checked.