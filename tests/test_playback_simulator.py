"""Server-side playback simulator and global calendar acceptance checks."""

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import admin_v2


class _Scalars:
    def __init__(self, values):
        self._values = list(values)

    def all(self):
        return list(self._values)


class _Result:
    def __init__(self, many=None, one=None):
        self._many = list(many or [])
        self._one = one

    def scalars(self):
        return _Scalars(self._many)

    def scalar_one_or_none(self):
        return self._one

    def scalar_one(self):
        return self._one


class _Db:
    def __init__(self, results):
        self._results = list(results)

    async def execute(self, _stmt):
        return self._results.pop(0)


@pytest.mark.asyncio
async def test_simulator_uses_playback_resolver_without_mutating(monkeypatch):
    video = SimpleNamespace(id=12, filename="new-year.mp4", is_active=True, subscription_end=None)
    captured = {}

    async def fake_get_active_video(content_id, db, **kwargs):
        captured.update(kwargs)
        return {
            "video": video,
            "source": "date_rule",
            "schedule_id": None,
            "expires_in": 42,
        }

    monkeypatch.setattr(admin_v2, "get_active_video", fake_get_active_video)
    db = _Db([_Result(one=1)])
    user = SimpleNamespace(is_super_admin=True, company_id=1)

    result = await admin_v2.simulate_playback(
        7,
        admin_v2.PlaybackSimulationRequest(
            at=datetime(2026, 12, 31, 18, 30, tzinfo=timezone(timedelta(hours=3))),
            timezone="Europe/Moscow",
        ),
        current_user=user,
        db=db,
    )

    assert result["at"] == "2026-12-31T15:30:00Z"
    assert result["local_date"] == "2026-12-31"
    assert result["video_id"] == 12
    assert result["source"] == "date_rule"
    assert result["mutated"] is False
    assert any("date rule matched 2026-12-31" in item for item in result["explanations"])
    assert captured["timezone_name"] == "Europe/Moscow"
    assert captured["at"] == datetime(2026, 12, 31, 15, 30, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_simulator_rejects_unknown_timezone_and_foreign_content(monkeypatch):
    async def fake_get_active_video(*args, **kwargs):  # pragma: no cover - must not run
        raise AssertionError("resolver must not be called")

    monkeypatch.setattr(admin_v2, "get_active_video", fake_get_active_video)
    user = SimpleNamespace(is_super_admin=True, company_id=1)

    with pytest.raises(HTTPException) as exc:
        await admin_v2.simulate_playback(
            7,
            admin_v2.PlaybackSimulationRequest(at=datetime(2026, 1, 1), timezone="Mars/Olympus"),
            current_user=user,
            db=_Db([]),
        )
    assert exc.value.status_code == 400

    with pytest.raises(HTTPException) as exc:
        await admin_v2.simulate_playback(
            7,
            admin_v2.PlaybackSimulationRequest(at=datetime(2026, 1, 1)),
            current_user=SimpleNamespace(is_super_admin=False, company_id=2),
            db=_Db([_Result(one=None)]),
        )
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_global_calendar_resolves_every_day_with_playback_engine(monkeypatch):
    content = SimpleNamespace(
        id=7, order_number="ORD-1", project_id=3, company_id=1,
    )
    video = SimpleNamespace(id=99, filename="story.mp4")
    calls = []

    async def fake_get_active_video(content_id, db, **kwargs):
        calls.append(kwargs["at"])
        return {"video": video, "source": "active_default", "schedule_id": None, "expires_in": 2}

    monkeypatch.setattr(admin_v2, "get_active_video", fake_get_active_video)
    db = _Db([_Result(many=[content]), _Result(many=[])])

    result = await admin_v2.calendar_events(
        from_=date(2026, 1, 1),
        to=date(2026, 1, 3),
        tz_name="UTC",
        current_user=SimpleNamespace(is_super_admin=True, company_id=1),
        db=db,
    )

    assert len(result["events"]) == 3
    assert len(calls) == 3
    assert result["events"][0]["video_id"] == 99
    assert result["events"][0]["source"] == "active_default"
    assert any("expires" in warning for warning in result["events"][0]["warnings"])
    assert calls[0] == datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_global_calendar_rejects_bad_range():
    with pytest.raises(HTTPException) as exc:
        await admin_v2.calendar_events(
            from_=date(2026, 1, 10),
            to=date(2026, 1, 1),
            current_user=SimpleNamespace(is_super_admin=True, company_id=1),
            db=_Db([]),
        )
    assert exc.value.status_code == 400
