# V-Portal 1.1.0 — physical device acceptance

Offline mode is **not** complete until this list passes on a real phone.
An emulator does not confirm AR tracking.

## Preparation

- [ ] Signed AAB built with the **existing** release key (`portal-ar`), same
      `applicationId ru.neuroimagen.arviewer`, `versionCode 7`. Trigger the
      manual workflow `Actions → Android build (manual / release)` with
      `build_type=aab`; it runs unit tests/lint and verifies the signing block
      before uploading the AAB artifact.
- [ ] Update installed over 1.0.6 without losing data (saved codes, prefs,
      `filesDir/offline/`).
- [ ] Phone connected to Wi-Fi; a fresh QR code printed/available.
- [ ] Record: phone model, Android version, ARCore version, app build.

## Mandatory offline journey

1. [ ] Open app, scan the QR with the camera.
2. [ ] Preparation screen shows real stages and progress (no fake timer).
3. [ ] Wait for 100% / "Available offline".
4. [ ] Open "My codes" — the code is present exactly once (dedupe by UUID).
5. [ ] Fully close the app.
6. [ ] Enable airplane mode (no Wi-Fi, no mobile data).
7. [ ] Reopen app, choose the saved code — no QR scan needed.
8. [ ] Point camera at the physical marker: recognition succeeds.
9. [ ] Video plays from local file **with sound**.
10. [ ] Move camera away: video continues centered; audio button appears
        (floating mode starts muted).
11. [ ] Tap the audio button: sound on/off, icon and label match actual audio.
12. [ ] Return camera to marker: audio button disappears, video resumes from
        the same position, no restart from zero.
13. [ ] Reboot the phone and repeat steps 7–12.

## Failure scenarios

- [ ] Phone on mobile network but API/storage unreachable → falls back to the
      saved package, does not spin forever.
- [ ] Interrupt download at ~50% → resume from `.part` via Range, or clean
      restart if server ignores Range; no "READY" until fully verified.
- [ ] Corrupt the local video file → app detects size/checksum mismatch and
      offers re-download; does not show a broken "READY" package.
- [ ] Signed URL expires mid-download → one URL refresh, then retry.
- [ ] Video replaced on server with the same UUID/video.id → new revision
      downloads to a new filename; old package stays until the new one is ready.
- [ ] Low disk space → clear message and storage-management guidance.
- [ ] Clear temporary cache → saved codes and offline media survive.
- [ ] Content/history expires → offline playback stops; cache does not bypass it.
- [ ] Repeated QR scan with `forceRefresh` does not block offline viewing.
- [ ] Device without ARCore → clear message, no install prompt until user acts.
- [ ] Device with outdated ARCore → update message.
- [ ] Low-resolution/budget phone → bottom bar fits at 320/360/393/412/600 dp,
      48dp touch targets, no overflow, large system font works.

## Analytics sanity

- [ ] Device diagnostics appear in Admin v2 "Совместимость устройств" counted
      by unique installation_id; UNKNOWN is separate from UNSUPPORTED.
- [ ] Events from the offline journey arrive with unique event_id and no
      duplicates after a retry.

## Sign-off

Offline mode may be declared ready only after every box above is checked and
the test report (device, build SHA, date) is attached to the release ticket.
