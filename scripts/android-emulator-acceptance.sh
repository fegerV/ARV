#!/usr/bin/env bash
set -uo pipefail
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
