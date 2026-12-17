"""Regression tests for signed local media URLs and direct storage serving.

Tenant media under ``/storage`` must never be readable without a path-bound
HMAC signature. These tests pin the behaviour of the signing helpers, the
FastAPI storage route (including HTTP Range), the Nginx auth subrequest
endpoint and the production Nginx configuration.
"""

from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest


def _parse_query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


class TestStorageUrlSigning:
    def test_round_trip_and_path_binding(self):
        from app.utils.signed_urls import (
            build_signed_storage_url,
            verify_storage_signature,
        )

        url = build_signed_storage_url("VertexAR/project/ORD-1/photo.png")
        parts = urlsplit(url)
        assert parts.path == "/storage/VertexAR/project/ORD-1/photo.png"
        query = _parse_query(url)
        assert verify_storage_signature(
            "VertexAR/project/ORD-1/photo.png", query["exp"], query["sig"]
        )
        # A signature for one path cannot be replayed for another file/tenant.
        assert not verify_storage_signature(
            "VertexAR/other-tenant/ORD-2/photo.png", query["exp"], query["sig"]
        )
        # Tampering with the expiry invalidates the signature.
        assert not verify_storage_signature(
            "VertexAR/project/ORD-1/photo.png", int(query["exp"]) + 60, query["sig"]
        )

    def test_expired_and_missing_signature_rejected(self):
        from app.utils.signed_urls import (
            _storage_signature,
            verify_storage_signature,
        )

        expired_exp = int(time.time()) - 5
        sig = _storage_signature("VertexAR/p/1/photo.png", expired_exp)
        assert not verify_storage_signature(
            "VertexAR/p/1/photo.png", expired_exp, sig
        )
        assert not verify_storage_signature("VertexAR/p/1/photo.png", None, None)
        assert not verify_storage_signature(
            "VertexAR/p/1/photo.png", int(time.time()) + 60, "deadbeef"
        )

    def test_signing_is_deterministic_within_bucket_and_unicode_safe(self):
        from app.utils.signed_urls import (
            build_signed_storage_url,
            verify_storage_signature,
        )

        rel = "VertexAR/Проект/ORD 1/фото.png"
        first = build_signed_storage_url(rel)
        second = build_signed_storage_url(rel)
        assert first == second
        query = _parse_query(first)
        assert verify_storage_signature(rel, query["exp"], query["sig"])

    def test_traversal_and_empty_paths_are_rejected(self):
        from app.utils.signed_urls import normalize_storage_path

        for bad in ("", "..", "../secret", "a/../../secret", "a//b", "a/./b"):
            with pytest.raises(ValueError):
                normalize_storage_path(bad)

    def test_sign_media_url_preserves_origin_and_skips_non_local_urls(self):
        from app.utils.signed_urls import sign_media_url, verify_storage_signature

        absolute = sign_media_url(
            "https://ar.example.test/storage/VertexAR/p/1/video.mp4"
        )
        parts = urlsplit(absolute)
        assert parts.scheme == "https"
        assert parts.netloc == "ar.example.test"
        assert parts.path == "/storage/VertexAR/p/1/video.mp4"
        query = _parse_query(absolute)
        assert verify_storage_signature(
            "VertexAR/p/1/video.mp4", query["exp"], query["sig"]
        )

        # Idempotent: signing an already signed URL yields the same URL.
        assert sign_media_url(absolute) == absolute

        for untouched in (
            None,
            "",
            "yadisk://company/path/photo.jpg",
            "/api/storage/yd-file?path=x&company_id=1&exp=1&sig=abc",
            "/static/app.js",
            "https://cdn.example.com/photo.jpg",
        ):
            assert sign_media_url(untouched) == untouched

    def test_sign_media_fields_signs_only_known_fields(self):
        from app.utils.signed_urls import sign_media_fields

        payload = {
            "photo_url": "/storage/a/photo.png",
            "video_url": "/api/storage/yd-file?path=x",
            "order_number": "/storage/not-a-url-field",
        }
        sign_media_fields(payload, ("photo_url", "video_url"))
        assert "sig=" in payload["photo_url"]
        assert payload["video_url"] == "/api/storage/yd-file?path=x"
        assert payload["order_number"] == "/storage/not-a-url-field"


@pytest.mark.asyncio
async def test_storage_route_rejects_unsigned_and_serves_signed_with_range(
    tmp_path, monkeypatch
):
    from app.core.config import settings
    from app.main import app
    from app.utils.signed_urls import build_signed_storage_url

    monkeypatch.setattr(settings, "STORAGE_BASE_PATH", str(tmp_path))
    relative = "VertexAR/qa/ORD-1/video.mp4"
    target = tmp_path / relative
    target.parent.mkdir(parents=True)
    target.write_bytes(b"0123456789")

    signed = build_signed_storage_url(relative)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Old unsigned links must not bypass authorization.
        unsigned = await client.get(f"/storage/{relative}")
        assert unsigned.status_code == 403

        # A valid signature serves the exact bytes.
        ok = await client.get(signed)
        assert ok.status_code == 200
        assert ok.content == b"0123456789"

        # Range requests work for <video> seeking.
        ranged = await client.get(signed, headers={"Range": "bytes=2-5"})
        assert ranged.status_code == 206
        assert ranged.content == b"2345"
        assert ranged.headers["content-range"] == "bytes 2-5/10"

        head = await client.head(signed)
        assert head.status_code == 200
        assert head.headers["content-length"] == "10"

        # The same signature cannot be replayed against another tenant's path.
        other_path = "VertexAR/other/ORD-2/video.mp4"
        other_file = tmp_path / other_path
        other_file.parent.mkdir(parents=True)
        other_file.write_bytes(b"secret")
        query = _parse_query(signed)
        replay = await client.get(
            f"/storage/{other_path}?exp={query['exp']}&sig={query['sig']}"
        )
        assert replay.status_code == 403
        assert replay.content != b"secret"

        missing = await client.get(build_signed_storage_url("VertexAR/none/missing.png"))
        assert missing.status_code == 404


@pytest.mark.asyncio
async def test_authorize_media_endpoint_validates_original_uri():
    from app.main import app
    from app.utils.signed_urls import build_signed_storage_url

    relative = "VertexAR/qa/ORD-1/photo.png"
    signed = build_signed_storage_url(relative)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        valid = await client.get(
            "/api/storage/authorize-media", headers={"X-Original-URI": signed}
        )
        assert valid.status_code == 200

        unsigned = await client.get(
            "/api/storage/authorize-media",
            headers={"X-Original-URI": f"/storage/{relative}"},
        )
        assert unsigned.status_code == 403

        missing_header = await client.get("/api/storage/authorize-media")
        assert missing_header.status_code == 403

        foreign = await client.get(
            "/api/storage/authorize-media",
            headers={"X-Original-URI": "/storage/VertexAR/other/ORD-2/photo.png"},
        )
        assert foreign.status_code == 403


def test_nginx_storage_location_requires_auth_subrequest():
    """Production Nginx must not serve /storage publicly again."""
    config = (
        Path(__file__).resolve().parent.parent / "deploy" / "nginx" / "arv.conf"
    ).read_text(encoding="utf-8")

    assert "location = /_media_auth" in config
    assert "proxy_pass http://arv_backend/api/storage/authorize-media;" in config
    assert "proxy_set_header X-Original-URI $request_uri;" in config

    storage_block = config.split("location /storage/", 1)[1].split("}", 1)[0]
    assert "auth_request /_media_auth;" in storage_block
    assert "alias /opt/arv/storage/;" in storage_block
    assert "Cache-Control \"public" not in storage_block
