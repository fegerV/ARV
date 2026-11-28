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
async def test_update_rotation_rejects_foreign_video_ids():
    from app.api.routes import rotation
    from app.models.video_rotation_schedule import VideoRotationSchedule

    sched = SimpleNamespace(id=12, ar_content_id=41)
    ar_content = SimpleNamespace(id=41, company_id=1)

    class _EmptyIds:
        def scalars(self):
            return SimpleNamespace(all=lambda: [])

    class _Db:
        def __init__(self):
            self.get_map = {
                (VideoRotationSchedule, 12): sched,
                (rotation.ARContent, 41): ar_content,
            }
            self.commits = 0

        async def get(self, model, pk):
            return self.get_map.get((model, pk))

        async def execute(self, _stmt):
            return _EmptyIds()

        async def commit(self):
            self.commits += 1

    db = _Db()
    with pytest.raises(HTTPException) as exc:
        await rotation.update_rotation(
            12,
            {"default_video_id": "999"},
            current_user=SimpleNamespace(is_super_admin=True),
            db=db,
        )
    assert exc.value.status_code == 400
    assert db.commits == 0


@pytest.mark.asyncio
async def test_get_active_video_uses_normalized_now_for_time_of_day(monkeypatch):
    from app.services import video_scheduler

    seen = {}

    async def fake_rule(*_args, **_kwargs):
        return SimpleNamespace(
            time_of_day=None, date_rules=[], rotation_type="fixed",
            default_video_id=None, video_sequence=[],
        )

    async def no_schedules(*_args, **_kwargs):
        return []

    def fake_rotation_applies(_rule, check_date, at, _tz):
        seen["at"] = at
        return check_date

    monkeypatch.setattr(video_scheduler, "get_rotation_rule", fake_rule)
    monkeypatch.setattr(video_scheduler, "get_videos_with_active_schedules", no_schedules)
    monkeypatch.setattr(video_scheduler, "rotation_applies", fake_rotation_applies)

    content = SimpleNamespace(id=1, active_video_id=None, rotation_state=0)

    class _Db:
        async def get(self, model, pk):
            return content if model is video_scheduler.ARContent else None

        async def execute(self, _stmt):
            return SimpleNamespace(
                scalar_one_or_none=lambda: None,
                scalars=lambda: SimpleNamespace(all=lambda: []),
            )

    await video_scheduler.get_active_video(1, _Db())
    assert seen["at"] is not None
    assert seen["at"].tzinfo is not None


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
