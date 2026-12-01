#!/usr/bin/env bash
set -uo pipefail
./android/gradlew -p android connectedDebugAndroidTest --no-daemon --stacktrace
test_result=$?
mkdir -p artifacts/android-acceptance
adb pull /sdcard/Android/data/ru.neuroimagen.arviewer/files/acceptance artifacts/android-acceptance || true
adb logcat -d > artifacts/android-acceptance/logcat.txt
exit "$test_result"
