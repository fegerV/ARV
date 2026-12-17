"""Creation idempotency: key validation and the replay short-circuit.

These are unit-level checks that run without OpenCV; the HTTP round trip with
a real database lives in tests/integration/test_create_upload_http.py.
"""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.api.routes import ar_content as routes


def _request(headers=None) -> Request:
    # Raw ASGI header bytes; Starlette decodes them as latin-1, so a non-ASCII
    # key arrives as mojibake exactly like a malformed real request.
    raw = [(k.lower().encode("latin-1"), v.encode("utf-8")) for k, v in (headers or {}).items()]
    return Request({"type": "http", "method": "POST", "path": "/", "headers": raw})


def test_creation_key_is_optional():
    assert routes._read_creation_key(_request()) is None


def test_creation_key_accepts_the_documented_alphabet():
    assert routes._read_creation_key(_request({"Idempotency-Key": "a" * 16})) == "a" * 16
    assert routes._read_creation_key(
        _request({"Idempotency-Key": "create-retry_01-abcdefghij"})
    ) == "create-retry_01-abcdefghij"


@pytest.mark.parametrize(
    "key",
    ["short", "has spaces in it", "x" * 65, "ключ-0123456789", "slash/0123456789"],
)
def test_creation_key_rejects_unsafe_values(key):
    with pytest.raises(HTTPException) as excinfo:
        routes._read_creation_key(_request({"Idempotency-Key": key}))
    assert excinfo.value.status_code == 400


@pytest.mark.asyncio
async def test_replay_returns_the_existing_object_before_any_file_work(monkeypatch):
    existing = SimpleNamespace(
        id=7,
        order_number="ORD-7",
        unique_id="11111111-1111-1111-1111-111111111111",
        qr_code_url="/storage/qr/7.png",
        photo_url="/storage/photo.png",
        video_url="/storage/video.mp4",
    )
    seen = {}

    async def fake_find(db, company_id, creation_key):
        seen["company_id"] = company_id
        seen["key"] = creation_key
        return existing

    monkeypatch.setattr(routes, "_find_created", fake_find)

    result = await routes._create_ar_content(
        company_id=1,
        project_id=2,
        customer_name=None,
        customer_phone=None,
        customer_email=None,
        duration_years=1,
        photo_file=None,  # must never be touched on replay
        video_file=None,
        db=None,
        auto_enhance=False,
        background_tasks=None,
        creation_key="k" * 16,
    )

    assert result.id == 7
    assert result.order_number == "ORD-7"
    assert result.unique_id == "11111111-1111-1111-1111-111111111111"
    assert result.public_link.endswith("11111111-1111-1111-1111-111111111111")
    assert seen == {"company_id": 1, "key": "k" * 16}
