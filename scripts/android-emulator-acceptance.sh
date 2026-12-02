#!/usr/bin/env bash
set -uo pipefail
# A headless emulator starts the daydream/screensaver after a minute of idle
# time. The dream window then covers the app and UiAutomator cannot see any
# activity content, which makes the first test in a run fail intermittently.
adb wait-for-device
adb shell input keyevent KEYCODE_WAKEUP || true
adb shell wm dismiss-keyguard || true
adb shell settings put system screen_off_timeout 2147483647 || true
adb shell settings put global stay_on_while_plugged_in 3 || true
adb shell svc power stayon true || true
./android/gradlew -p android connectedDebugAndroidTest --no-daemon --stacktrace
test_result=$?
mkdir -p artifacts/android-acceptance
# UTP uninstalls the app after the run. Android/media survives uninstall, so
# screenshots written there are still pullable as release evidence.
adb pull /sdcard/Android/media/ru.neuroimagen.arviewer/additional_test_output \
  artifacts/android-acceptance/screenshots || true
adb pull /sdcard/Android/data/ru.neuroimagen.arviewer/files/acceptance artifacts/android-acceptance || true
adb logcat -d > artifacts/android-acceptance/logcat.txt
exit "$test_result"
