#!/usr/bin/env bash
set -uo pipefail
# A headless emulator starts the daydream/screensaver after a minute of idle
# time. The dream window then covers the app and UiAutomator cannot see any
# activity content, which made the first test in a run fail intermittently.
adb wait-for-device
adb shell input keyevent KEYCODE_WAKEUP || true
adb shell wm dismiss-keyguard || true
adb shell settings put system screen_off_timeout 2147483647 || true
adb shell settings put global stay_on_while_plugged_in 3 || true
adb shell svc power stayon true || true
./android/gradlew -p android connectedDebugAndroidTest --no-daemon --stacktrace
test_result=$?
mkdir -p artifacts/android-acceptance
# The app writes screenshots to its media directory, which survives the
# uninstall UTP performs after the run and can still be pulled from adb.
evidence=/sdcard/Android/media/ru.neuroimagen.arviewer/acceptance
adb shell ls -la "$evidence" > artifacts/android-acceptance/device-evidence-listing.txt 2>&1 || true
adb pull "$evidence" artifacts/android-acceptance/screenshots || true
adb pull /sdcard/Android/media/ru.neuroimagen.arviewer/additional_test_output \
  artifacts/android-acceptance/utp-output || true
adb logcat -d > artifacts/android-acceptance/logcat.txt
if [ "$test_result" -eq 0 ]; then
  shopt -s nullglob
  screenshots=(artifacts/android-acceptance/screenshots/*.png)
  if [ "${#screenshots[@]}" -eq 0 ]; then
    echo "::error::Instrumented tests passed but produced no screenshots"
    exit 1
  fi
  echo "Collected ${#screenshots[@]} acceptance screenshots"
fi
exit "$test_result"
