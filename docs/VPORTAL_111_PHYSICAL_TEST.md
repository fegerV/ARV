# V-Portal 1.1.1 — physical acceptance

> 2026-12-03 integration update: see [integration report](INTEGRATION_2026_12_03.md) for the new media migration, manifest/status contracts, observed checks and outstanding gates. Production rollout remains NO-GO; earlier green runs do not certify the integrated PR head. Physical checks are not marked complete.


Build: signed release APK from the `app-release-apk` CI artifact,
`versionName 1.1.1`, `versionCode 8`, same `applicationId` and signing key as
1.1.0. Record phone model, Android version, ARCore version and build SHA.

## Gallery

- [ ] Install over 1.1.0: saved codes, names, favourites and offline media survive.
- [ ] "Мои коды" opens with a toolbar and back arrow; there is no bottom back button.
- [ ] Cards show a large marker preview, a neutral "AR-история" or user-defined
      title (never a UUID/order number as the title), an offline status badge,
      a favourite star and exactly one primary action.
- [ ] Grid is 2 columns on a phone; 320 dp shows one readable column without
      clipping; status bar, navigation bar, cutout and keyboard do not overlap content.
- [ ] Search filters by title; All / Offline / Favorites work and the empty
      state offers "Сканировать QR".
- [ ] Three-dot menu contains update, rename, show QR, share, favourite, info,
      remove files and remove code; both destructive items ask for confirmation.
- [ ] "Show QR" displays a real scannable code; scanning it opens
      `https://ar.neuroimagen.ru/view/{uuid}`; Share sends the same full URL.
- [ ] "Remove files" keeps the card, title, favourite and preview; "Remove code"
      deletes the whole package.

## Previews and upgrade recovery

- [ ] Existing 1.1.0 records gain a thumbnail automatically after upgrade.
- [ ] Preview is generated from the local marker while offline (no server request).
- [ ] Updating a history changes the thumbnail only after the new marker is
      verified; a failed update leaves the old thumbnail and package intact.

## Preparation and errors

- [ ] QR scan, public link, saved-code "Open AR", Retry and Update all show one
      progress screen with real stages and combined MB/% (indeterminate when the
      total is unknown), then open AR only when the package is complete.
- [ ] Cancel and system Back during download stop the work; a late network
      response never opens AR.
- [ ] With no network and a verified package, "Смотреть офлайн" opens AR; with
      expired/deactivated content the offline action is hidden.
- [ ] Error panel exposes Back, Retry, My codes, Home and the offline action
      when applicable; no URLs, IPs, tokens or raw HTTP text are shown.

## Offline playback (regression of 1.1.0)

- [ ] Airplane mode: saved code opens, marker is recognised, video plays with sound.
- [ ] Floating mode and audio button behave as in 1.1.0; video resumes from the
      same position when the marker returns.
- [ ] Corrupt a local file: status is no longer "Ready offline"; re-download fixes it.

## Recording quality

- [ ] The bottom bar shows a text label (`HD / 30 FPS` etc.), not an abstract icon.
- [ ] Tapping it opens a compact dark popup with only device-supported modes.
- [ ] Selection persists across restarts; the control is disabled while recording;
      touch targets remain at least 48 dp.

## Screenshot matrix

Capture the gallery, the progress screen, the error screen and the bottom bar at
320, 360, 393 and 412 dp, and again with the largest system font/display size.
Check for clipping, overlap and missing 48 dp targets. Screenshots are evidence,
not a substitute for AR tracking on the physical marker.

## Sign-off

Every box must be checked and the report (device, build SHA, date, screenshots)
attached to the release ticket. `ar.neuroimagen.ru` must have a valid TLS
certificate for the network-dependent cases.
