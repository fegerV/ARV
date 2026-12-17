"""Exercise signed 1.1.0 -> 1.1.1 on a disposable, rootable Android emulator."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import zlib

PACKAGE = "ru.neuroimagen.arviewer"
DATA = f"/data/user/0/{PACKAGE}/files/offline"
OUTPUT = Path("artifacts/android-upgrade")
OUTPUT.mkdir(parents=True, exist_ok=True)


def adb(*args, check=True):
    return subprocess.run(["adb", *args], check=check, capture_output=True, text=True, timeout=90).stdout.strip()


def screenshot(name):
    with (OUTPUT / f"{name}.png").open("wb") as stream:
        subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=stream, check=True, timeout=30)


def root():
    adb("root")
    adb("wait-for-device")
    assert adb("shell", "id", "-u") == "0", "Acceptance requires a rootable emulator"


def marker(index):
    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))
    rows = b"".join(b"\0" + bytes([30 + index * 10, 150, 90]) * 640 for _ in range(480))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", 640, 480, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def assert_records():
    records = json.loads(adb("shell", "cat", f"{DATA}/saved_codes.json"))
    assert len(records) == 12
    for index, record in enumerate(records):
        assert (record.get("uniqueId") or record.get("a")) == f"upgrade-fixture-{index}"
        assert (record.get("displayName") or record.get("b")) == f"Saved story {index}"
        assert record.get("isFavorite", record.get("h")) == (index == 0)
        assert record.get("addedAtMillis", record.get("e")) == 1000 + index


def open_gallery(name):
    adb("shell", "am", "start", "-n", f"{PACKAGE}/.SavedCodesActivity")
    deadline = time.monotonic() + 45
    count = 0
    while time.monotonic() < deadline:
        count = len(adb("shell", "find", DATA, "-name", "preview_*.webp").splitlines())
        if count == 12:
            break
        time.sleep(0.5)
    assert count == 12, f"Expected 12 migrated previews, found {count}"
    assert_records()
    time.sleep(1)
    screenshot(name)


assert adb("shell", "getprop", "ro.kernel.qemu") == "1", "Never run against a physical device"
root()
adb("uninstall", PACKAGE, check=False)  # Only cleans the disposable emulator before the old install.
adb("install", sys.argv[1])
adb("shell", "cmd", "connectivity", "airplane-mode", "enable")
adb("shell", "svc", "wifi", "disable")
adb("shell", "pm", "grant", PACKAGE, "android.permission.CAMERA")
adb("shell", "pm", "grant", PACKAGE, "android.permission.RECORD_AUDIO")
adb("shell", "am", "start", "-n", f"{PACKAGE}/.MainActivity")
adb("shell", "am", "force-stop", PACKAGE)
uid = adb("shell", "stat", "-c", "%u", f"/data/user/0/{PACKAGE}")

with tempfile.TemporaryDirectory() as directory:
    offline = Path(directory) / "offline"
    offline.mkdir()
    records = []
    for index in range(12):
        identity = f"upgrade-fixture-{index}"
        package = offline / hashlib.sha256(identity.encode()).hexdigest()[:32]
        package.mkdir()
        (package / "marker_legacy.bin").write_bytes(marker(index))
        # Actual obfuscated field names from the signed 1.1.0 APK.
        records.append(dict(a=identity, b=f"Saved story {index}", c=str(index), d=f"/view/{identity}",
                            e=1000 + index, f=2000 + index, g=3000 + index, h=index == 0, i="QUEUED"))
    (offline / "saved_codes.json").write_text(json.dumps(records))
    adb("shell", "mkdir", "-p", f"/data/user/0/{PACKAGE}/files")
    adb("push", str(offline), f"/data/user/0/{PACKAGE}/files/")
    adb("shell", "chown", "-R", f"{uid}:{uid}", DATA)

assert_records()
# No uninstall, clearing data, or downgrade occurs between these two versions.
installation = adb("install", "-r", sys.argv[2])
assert "Success" in installation
assert adb("shell", "stat", "-c", "%u", f"/data/user/0/{PACKAGE}") == uid
assert_records()
open_gallery("signed-upgrade-gallery")
adb("reboot")
adb("wait-for-device")
deadline = time.monotonic() + 120
while adb("shell", "getprop", "sys.boot_completed") != "1":
    assert time.monotonic() < deadline, "Emulator reboot timed out"
    time.sleep(1)
root()
adb("shell", "cmd", "connectivity", "airplane-mode", "enable")
open_gallery("signed-upgrade-after-reboot")
(OUTPUT / "result.json").write_text(json.dumps({
    "old_version": "1.1.0", "new_version": "1.1.1", "install_replace": installation,
    "preserved_records": 12, "migrated_previews": 12, "same_uid": True,
    "airplane_mode_after_reboot": True, "physical_ar_playback_tested": False,
}, indent=2))
print("Signed upgrade preserved all 12 records and restored previews, including after offline reboot.")
