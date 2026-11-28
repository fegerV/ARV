"""Regression tests for final stabilization (timezone, authz, AI, cache)."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.models.user import User
from app.schemas.settings import GeneralSettings


def test_general_settings_requires_valid_iana_timezone():
    assert GeneralSettings(timezone="Asia/Yekaterinburg").timezone == "Asia/Yekaterinburg"
    with pytest.raises(ValidationError):
        GeneralSettings(timezone="Mars/Olympus")


@pytest.mark.asyncio
async def test_rotation_rejects_video_from_another_content():
    from app.api.routes import rotation

    ar_content = SimpleNamespace(id=1, company_id=1)

    class _EmptyIds:
        def scalars(self):
            return SimpleNamespace(all=lambda: [])

    class _Db:
        async def execute(self, _stmt):
            return _EmptyIds()

    with pytest.raises(HTTPException) as exc:
        await rotation.validate_video_ids({"default_video_id": 99}, 1, _Db())
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_direct_delete_handler_checks_permission():
    from app.api.routes.ar_content import delete_ar_content_by_id

    user = User(email="viewer@test.local", hashed_password="x", full_name="V", role="user", is_active=True)
    with pytest.raises(HTTPException) as exc:
        await delete_ar_content_by_id(
            request=SimpleNamespace(),
            content_id=1,
            background_tasks=None,
            db=SimpleNamespace(),
            current_user=user,
        )
    assert exc.value.status_code == 403
    assert exc.value.detail == "Permission required: content.manage"


@pytest.mark.asyncio
async def test_ai_generation_is_disabled_without_provider(monkeypatch):
    from app.api.routes import ai

    monkeypatch.setattr(ai.settings, "AI_PROVIDER_ENABLED", False)
    with pytest.raises(HTTPException) as exc:
        await ai.start_ai_processing(
            payload=SimpleNamespace(ar_content_id=1, model_version=None),
            background_tasks=SimpleNamespace(),
            db=SimpleNamespace(),
            current_user=SimpleNamespace(id=1),
        )
    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_stale_if_none_match_never_returns_304_for_manifest(monkeypatch):
    from app.api.routes import viewer

    payload = {
        "manifest_version": "1",
        "unique_id": "u-1",
        "marker_image_url": "/m.png",
        "status": "ready",
        "video": {"id": 2, "video_url": "/new.mp4", "selection_source": "date_rule"},
    }

    async def cached(_unique_id):
        return payload

    async def no_view(*_args):
        pass

    monkeypatch.setattr(viewer, "_get_cached_manifest", cached)
    monkeypatch.setattr(viewer, "_record_view", no_view)

    request = SimpleNamespace(
        headers={"if-none-match": 'W/"stale"', "user-agent": "test"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    response = await viewer.get_viewer_manifest(
        unique_id="1d3e5f6a-1a2b-4c3d-8e4f-9a0b1c2d3e4f",
        request=request,
        db=SimpleNamespace(),
    )
    assert response.status_code == 200
    assert "new.mp4" in response.body.decode()
