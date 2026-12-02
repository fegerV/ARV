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
# The test mirrors screenshots here through the shell; start from a clean slate
# so a stale image can never stand in for a missing capture.
adb shell rm -rf /sdcard/Download/vportal-acceptance || true
./android/gradlew -p android connectedDebugAndroidTest --no-daemon --stacktrace
test_result=$?
mkdir -p artifacts/android-acceptance
adb shell ls -la /sdcard/Download/vportal-acceptance \
  > artifacts/android-acceptance/device-evidence-listing.txt 2>&1 || true
adb pull /sdcard/Download/vportal-acceptance artifacts/android-acceptance/screenshots || true
adb logcat -d > artifacts/android-acceptance/logcat.txt
if [ "$test_result" -eq 0 ]; then
  screenshot_count=$(find artifacts/android-acceptance -type f -name '*.png' | wc -l)
  if [ "$screenshot_count" -eq 0 ]; then
    echo "::error::Instrumented tests passed but produced no screenshots"
    exit 1
  fi
  echo "Collected ${screenshot_count} acceptance screenshots"
fi
exit "$test_result"
