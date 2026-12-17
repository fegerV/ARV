import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException


def test_viewer_routes_are_registered():
    from app.api.routes.viewer import router

    routes = {route.path for route in router.routes}

    assert "/viewer/{ar_content_id}/active-video" in routes
    assert "/ar/{unique_id}/active-video" in routes
    assert "/ar/{unique_id}/check" in routes
    assert "/ar/{unique_id}/manifest" in routes
    assert "/demo/list" in routes


def test_manifest_etag_tracks_only_playback_relevant_fields():
    from app.api.routes.viewer import _manifest_headers

    payload = {
        "manifest_version": "1",
        "unique_id": "u-1",
        "marker_image_url": "/marker.png",
        "expires_at": "2027-01-01T00:00:00",
        "status": "ready",
        "video": {"id": 1, "video_url": "/old.mp4", "selection_source": "active_default"},
    }
    headers = _manifest_headers(payload, "MISS")
    assert headers["X-Manifest-Version"] == "1"
    assert headers["X-Cache"] == "MISS"
    assert headers["Cache-Control"] == "private, no-store"

    same = dict(payload, video=dict(payload["video"]))
    assert _manifest_headers(same, "HIT")["ETag"] == headers["ETag"]

    new_story = dict(payload, video={"id": 2, "video_url": "/new.mp4", "selection_source": "date_rule"})
    assert _manifest_headers(new_story, "HIT")["ETag"] != headers["ETag"]


def _assert_signed_media_url(url: str, expected_path: str):
    """Assert *url* points at *expected_path* with a valid storage signature."""
    from urllib.parse import parse_qs, urlsplit

    from app.utils.signed_urls import verify_storage_signature

    parts = urlsplit(url)
    assert parts.path == expected_path
    query = parse_qs(parts.query)
    assert "exp" in query and "sig" in query
    assert verify_storage_signature(
        expected_path[len("/storage/"):], query["exp"][0], query["sig"][0]
    )


def test_viewer_helper_functions_cover_expected_cases():
    from app.api.routes import viewer

    assert viewer._parse_demo_index("demo_1") == 1
    assert viewer._parse_demo_index(" demo_5 ") == 5
    assert viewer._parse_demo_index("demo_6") is None
    assert viewer._parse_demo_index("abc") is None

    from urllib.parse import urlsplit

    signed_a = viewer._absolute_url("/storage/demo/file.jpg")
    signed_b = viewer._absolute_url("storage/demo/file.jpg")
    assert urlsplit(signed_a).path.endswith("/storage/demo/file.jpg")
    assert urlsplit(signed_b).path.endswith("/storage/demo/file.jpg")
    _assert_signed_media_url(signed_a, "/storage/demo/file.jpg")
    _assert_signed_media_url(signed_b, "/storage/demo/file.jpg")
    assert viewer._absolute_url("https://cdn.example.com/file.jpg") == "https://cdn.example.com/file.jpg"

    # ARV-004: the proxy URL must be HMAC-signed so it cannot be forged.
    from urllib.parse import parse_qs, urlparse

    from app.utils.signed_urls import verify_yd_file_signature

    signed = viewer._yadisk_proxy_url("yadisk://company/demo/file.mp4", 42)
    assert signed.startswith("/api/storage/yd-file?")
    query = {k: v[0] for k, v in parse_qs(urlparse(signed).query).items()}
    assert query["path"] == "company/demo/file.mp4"
    assert query["company_id"] == "42"
    assert verify_yd_file_signature(
        query["path"], int(query["company_id"]), query["exp"], query["sig"]
    )


def test_parse_user_agent_recognizes_mobile_and_app_client():
    from app.api.routes import viewer

    device_type, browser_name, os_name = viewer._parse_user_agent(
        "VertexAR/1.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36"
    )

    assert device_type == "mobile"
    assert browser_name == "V-Portal App"
    assert os_name == "Android"


@pytest.mark.asyncio
async def test_demo_manifest_is_built_from_storage_files(monkeypatch):
    from app.api.routes import viewer

    temp_root = _make_workspace_temp_dir()
    demo_dir = temp_root / "Demo" / "demo_1"
    demo_dir.mkdir(parents=True)
    (demo_dir / "marker.jpg").write_bytes(b"marker")
    (demo_dir / "video.mp4").write_bytes(b"video")

    monkeypatch.setattr(viewer.settings, "STORAGE_BASE_PATH", str(temp_root))
    monkeypatch.setattr(viewer.settings, "PUBLIC_URL", "https://example.test")

    try:
        response = await viewer._build_demo_manifest(1)
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)

    payload = response.body.decode("utf-8")

    assert response.status_code == 200
    assert response.headers["X-Manifest-Version"] == viewer.VIEWER_MANIFEST_VERSION
    assert response.headers["X-Cache"] == "DEMO"
    assert '"unique_id":"demo_1"' in payload
    import json

    data = json.loads(payload)
    _assert_signed_media_url(
        data["marker_image_url"], "/storage/Demo/demo_1/marker.jpg"
    )
    _assert_signed_media_url(
        data["video"]["video_url"], "/storage/Demo/demo_1/video.mp4"
    )


@pytest.mark.asyncio
async def test_demo_manifest_returns_404_when_demo_files_are_missing(monkeypatch):
    from app.api.routes import viewer

    temp_root = _make_workspace_temp_dir()
    monkeypatch.setattr(viewer.settings, "STORAGE_BASE_PATH", str(temp_root))

    try:
        with pytest.raises(HTTPException) as exc_info:
            await viewer._build_demo_manifest(2)
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail.startswith("Demo content not found")


@pytest.mark.asyncio
async def test_viewer_content_check_supports_demo_mode(monkeypatch):
    from app.api.routes import viewer

    monkeypatch.setattr(viewer, "_demo_file_exists", lambda index: (True, True))

    result = await viewer.get_viewer_content_check("demo_3", db=SimpleNamespace())

    assert result == {"content_available": True}


@pytest.mark.asyncio
async def test_demo_list_returns_marker_urls_from_storage(monkeypatch):
    from app.api.routes import viewer

    temp_root = _make_workspace_temp_dir()
    demo_dir = temp_root / "Demo" / "demo_2"
    demo_dir.mkdir(parents=True)
    marker_path = demo_dir / "marker.png"
    marker_path.write_bytes(b"marker")

    monkeypatch.setattr(viewer.settings, "STORAGE_BASE_PATH", str(temp_root))
    monkeypatch.setattr(viewer.settings, "PUBLIC_URL", "https://example.test")

    try:
        response = await viewer.get_demo_list()
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)

    assert response["demos"][0]["marker_image_url"] is None
    assert response["demos"][1]["unique_id"] == "demo_2"
    assert response["demos"][1]["title"].endswith("2")
    _assert_signed_media_url(
        response["demos"][1]["marker_image_url"],
        "/storage/Demo/demo_2/marker.png",
    )


@pytest.mark.asyncio
async def test_manifest_endpoint_rejects_invalid_unique_id():
    from app.api.routes import viewer

    with pytest.raises(HTTPException) as exc_info:
        await viewer.get_viewer_manifest(
            unique_id="not-a-uuid",
            request=SimpleNamespace(headers={}, client=None),
            db=SimpleNamespace(),
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "Invalid unique_id format"


@pytest.mark.asyncio
async def test_manifest_endpoint_does_not_leak_internal_errors(monkeypatch):
    from app.api.routes import viewer

    async def no_cache(_unique_id):
        return None

    async def boom(*_args, **_kwargs):
        raise RuntimeError("secret storage path /srv/private")

    monkeypatch.setattr(viewer, "_get_cached_manifest", no_cache)
    monkeypatch.setattr(viewer, "_build_manifest", boom)

    with pytest.raises(HTTPException) as exc_info:
        await viewer.get_viewer_manifest(
            unique_id=str(uuid4()),
            request=SimpleNamespace(headers={}, client=None),
            db=SimpleNamespace(),
        )

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == "Manifest generation failed"
    assert "secret" not in str(exc_info.value.detail)


def _make_workspace_temp_dir():
    # Use the OS temp dir instead of a hardcoded drive path so the test runs
    # on any platform (a literal "e:/..." breaks on machines without E:).
    root = Path(tempfile.gettempdir()) / "arv-pytest" / f"viewer-{uuid4().hex}"
    root.mkdir(parents=True, exist_ok=True)
    return root


@pytest.mark.asyncio
async def test_get_viewer_landing_data_returns_absolute_urls(monkeypatch):
    from app.api.routes import viewer

    ar_content = SimpleNamespace(
        id=101,
        unique_id=str(uuid4()),
        company_id=None,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=5),
        duration_years=1,
        status="active",
        photo_url="/storage/photos/marker.jpg",
        photo_path=None,
        thumbnail_url=None,
        order_number="ORD-101",
    )
    video = SimpleNamespace(video_url="/storage/videos/clip.mp4")

    db = _FakeDb(
        execute_result=ar_content,
        get_result=None,
    )

    async def fake_get_active_video(ar_content_id, _db):
        assert ar_content_id == 101
        return {"video": video, "source": "fallback"}

    monkeypatch.setattr(viewer.settings, "PUBLIC_URL", "https://example.test")
    monkeypatch.setattr(viewer, "get_active_video", fake_get_active_video)

    result = await viewer.get_viewer_landing_data(ar_content.unique_id, db)

    assert result["order_number"] == "ORD-101"
    assert set(result) == {"photo_url", "preview_url", "video_url", "order_number"}
    _assert_signed_media_url(result["photo_url"], "/storage/photos/marker.jpg")
    _assert_signed_media_url(result["preview_url"], "/storage/photos/marker.jpg")
    _assert_signed_media_url(result["video_url"], "/storage/videos/clip.mp4")
    assert result["photo_url"].startswith("https://example.test/")
    assert result["video_url"].startswith("https://example.test/")


@pytest.mark.asyncio
async def test_get_viewer_content_check_returns_marker_generating_reason(monkeypatch):
    from app.api.routes import viewer

    ar_content = SimpleNamespace(
        id=7,
        unique_id=str(uuid4()),
        created_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=2),
        duration_years=1,
        status="active",
        photo_url="/storage/photos/marker.jpg",
        photo_path=None,
        marker_status="pending",
    )
    db = _FakeDb(execute_result=ar_content)

    result = await viewer.get_viewer_content_check(ar_content.unique_id, db)

    assert result == {"content_available": False, "reason": "marker_still_generating"}


@pytest.mark.asyncio
async def test_build_manifest_returns_payload_and_updates_rotation(monkeypatch):
    from app.api.routes import viewer

    unique_id = str(uuid4())
    ar_content = SimpleNamespace(
        id=11,
        unique_id=unique_id,
        company_id=None,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=10),
        duration_years=1,
        status="ready",
        photo_url="/storage/photos/marker.jpg",
        photo_path=None,
        marker_status="ready",
        order_number="ORD-11",
        marker_checksum="a" * 64,
        marker_size_bytes=123,
    )
    video = SimpleNamespace(
        id=22,
        filename="clip.mp4",
        checksum="b" * 64,
        size_bytes=456,
        video_url="/storage/videos/clip.mp4",
        preview_url="/storage/videos/clip-preview.jpg",
        duration=15,
        width=1080,
        height=1920,
        mime_type="video/mp4",
        rotation_type="sequential",
        is_active=True,
        subscription_end=None,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db = _FakeDb(execute_result=ar_content, get_result=None)
    request = SimpleNamespace(headers={"user-agent": "VertexAR/1.0 Android"}, client=SimpleNamespace(host="127.0.0.1"))
    seen = {"rotation_updates": 0, "recorded": 0, "cached": 0, "invalidated": 0}

    async def fake_get_active_video(ar_content_id, _db):
        assert ar_content_id == 11
        return {"video": video, "source": "rotation", "schedule_id": 5, "expires_in": 30}

    async def fake_update_rotation_state(_ar_content, _db):
        seen["rotation_updates"] += 1

    async def fake_record_view(_ar_content, _request, _db):
        seen["recorded"] += 1

    async def fake_next_boundary(*args):
        return None

    monkeypatch.setattr(viewer, "next_playback_boundary", fake_next_boundary)

    async def fake_set_cached_manifest(cache_unique_id, payload):
        seen["cached"] += 1
        assert cache_unique_id == unique_id
        assert payload["unique_id"] == unique_id

    monkeypatch.setattr(viewer.settings, "PUBLIC_URL", "https://example.test")
    monkeypatch.setattr(viewer, "get_active_video", fake_get_active_video)
    monkeypatch.setattr(viewer, "update_rotation_state", fake_update_rotation_state)
    monkeypatch.setattr(viewer, "_record_view", fake_record_view)
    monkeypatch.setattr(viewer, "_set_cached_manifest", fake_set_cached_manifest)

    async def fake_invalidate(_unique_id):
        seen["invalidated"] += 1

    monkeypatch.setattr(viewer, "invalidate_manifest", fake_invalidate)

    response = await viewer._build_manifest(unique_id, request, db)
    payload = response.body.decode("utf-8")

    assert response.status_code == 200
    assert response.headers["X-Cache"] == "MISS"
    assert '"unique_id":"' + unique_id + '"' in payload
    assert '"order_number":"ORD-11"' in payload
    assert '"selection_source":"rotation"' in payload
    import json

    manifest_data = json.loads(payload)
    _assert_signed_media_url(
        manifest_data["video"]["video_url"], "/storage/videos/clip.mp4"
    )
    _assert_signed_media_url(
        manifest_data["video"]["thumbnail_url"],
        "/storage/videos/clip-preview.jpg",
    )
    _assert_signed_media_url(
        manifest_data["marker_image_url"], "/storage/photos/marker.jpg"
    )
    # Sequential/cyclic rotation advances state; caching this response would
    # replay the old step, so it is invalidated and never stored.
    assert seen == {"rotation_updates": 1, "recorded": 1, "cached": 0, "invalidated": 1}
    first = json.loads(payload)
    assert first["marker_revision"] == "a" * 64
    assert first["marker_checksum"] == "a" * 64
    assert first["marker_size_bytes"] == 123
    assert first["video"]["video_revision"] == "b" * 64
    ar_content.updated_at = datetime.now(timezone.utc)
    video.updated_at = datetime.now(timezone.utc)
    ar_content.views_count = 999
    video.filename = "renamed.mp4"
    second = json.loads((await viewer._build_manifest(unique_id, request, db)).body)
    assert first["marker_revision"] == second["marker_revision"]
    assert first["video"]["video_revision"] == second["video"]["video_revision"]
    counts = dict(seen)
    await viewer._build_manifest(unique_id, request, db, observe=True)
    assert seen == counts  # diagnostics cannot count a view or advance rotation


@pytest.mark.asyncio
async def test_build_manifest_rejects_missing_marker(monkeypatch):
    from app.api.routes import viewer

    unique_id = str(uuid4())
    ar_content = SimpleNamespace(
        id=15,
        unique_id=unique_id,
        company_id=None,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=10),
        duration_years=1,
        status="active",
        photo_url="/storage/photos/marker.jpg",
        photo_path=None,
        marker_status="processing",
        order_number="ORD-15",
    )
    db = _FakeDb(execute_result=ar_content)

    monkeypatch.setattr(viewer.settings, "PUBLIC_URL", "https://example.test")

    with pytest.raises(HTTPException) as exc_info:
        await viewer._build_manifest(
            unique_id,
            SimpleNamespace(headers={}, client=None),
            db,
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "Marker is still being generated, try again later"


class _FakeScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _FakeDb:
    def __init__(self, execute_result=None, get_result=None):
        self.execute_result = execute_result
        self.get_result = get_result

    async def execute(self, _stmt):
        return _FakeScalarResult(self.execute_result)

    async def get(self, _model, _pk):
        return self.get_result
