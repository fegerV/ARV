"""Capture/verify API identity, schedules and actual media bytes after recovery."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from uuid import UUID


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url")
    parser.add_argument("content_id", type=int)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--token-file", type=Path, default=Path("/tmp/arv-ci.token"))
    args = parser.parse_args()
    token = args.token_file.read_text().strip()

    def request(url, data=None, method=None):
        # Media URLs may be relative or absolute. Replay their path on the
        # restored instance, so the test cannot accidentally read the original.
        parsed = urlsplit(urljoin(args.base_url, url))
        local = args.base_url.rstrip("/") + urlunsplit(("", "", parsed.path, parsed.query, ""))
        headers = {"Authorization": f"Bearer {token}"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        with urlopen(Request(local, data=json.dumps(data).encode() if data is not None else None,
                             headers=headers, method=method), timeout=30) as response:
            return response.read()

    def get(url):
        return json.loads(request(url))

    detail = get(f"/api/ar-content/{args.content_id}")
    unique_id = str(UUID(detail["unique_id"]))
    manifest = get(f"/api/viewer/ar/{unique_id}/manifest")
    assert manifest["unique_id"] == unique_id
    video_id = manifest["video"]["id"]
    schedule_url = f"/api/videos/ar-content/{args.content_id}/videos/{video_id}/schedules"
    if args.capture:
        schedule = json.loads(request(schedule_url, {
            "video_id": video_id, "start_time": "2030-01-01T10:00:00Z",
            "end_time": "2030-01-01T11:00:00Z", "description": "release smoke",
        }))
        updated = json.loads(request(f"{schedule_url}/{schedule['id']}", {
            "end_time": "2030-01-01T12:00:00Z", "description": "release smoke edited",
        }, method="PATCH"))
        assert updated["description"] == "release smoke edited"

    media = {
        "marker": manifest["marker_image_url"], "photo": manifest["photo_url"],
        "video": manifest["video"]["video_url"], "qr_png": detail["qr_code_url"],
        "qr_svg": f"/api/ar-content/{args.content_id}/qr-code.svg",
    }
    digests = {}
    for name, url in media.items():
        assert url, name
        data = request(url)
        assert data and not data.lstrip().lower().startswith(b"<!doctype html"), name
        if name == "qr_svg":
            assert b"<svg" in data
        if name == "qr_png":
            assert data.startswith(b"\x89PNG\r\n\x1a\n")
        digests[name] = hashlib.sha256(data).hexdigest()
    public_url = urljoin("http://localhost:8000", detail["public_url"] or detail["unique_link"])
    snapshot = {"unique_id": unique_id, "public_url": public_url, "video_id": video_id,
                "schedules": get(schedule_url), "media_sha256": digests}
    assert snapshot["schedules"], "schedule missing"
    if args.capture:
        args.snapshot.write_text(json.dumps(snapshot, indent=2))
    else:
        assert snapshot == json.loads(args.snapshot.read_text()), "restored data/media differs"
    print("UUID, public URL, edited schedule, QR and marker/photo/video bytes verified")


if __name__ == "__main__":
    main()
