from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException


def _video_ids_result(ids):
    return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: list(ids)))


def test_sanitise_payload_coerces_frontend_values():
    from app.api.routes.rotation import _sanitise_payload

    result = _sanitise_payload(
        {
            "id": 77,
            "default_video_id": "12",
            "no_repeat_days": "4",
            "notify_before_expiry_days": "9",
            "current_index": "2",
            "day_of_week": "5",
            "day_of_month": "10",
            "is_active": "false",
            "video_sequence": ["1", 2, None, "3"],
        }
    )

    assert "id" not in result
    assert result["default_video_id"] == 12
    assert result["no_repeat_days"] == 4
    assert result["notify_before_expiry_days"] == 9
    assert result["current_index"] == 2
    assert result["day_of_week"] == 5
    assert result["day_of_month"] == 10
    assert result["is_active"] is False
    assert result["video_sequence"] == [1, 2, 3]


@pytest.mark.asyncio
async def test_require_auth_rejects_missing_or_inactive_user(monkeypatch):
    from app.api.routes import auth
    from app.core.security import decode_token

    # A malformed token never decodes to a payload.
    assert decode_token("invalid") is None

    monkeypatch.setattr(auth, "_extract_request_token", lambda _request, token=None: "token")

    async def _no_user(_db, _token):
        return None

    monkeypatch.setattr(auth, "_get_user_from_token", _no_user)
    with pytest.raises(HTTPException) as missing_user:
        await auth.get_current_active_user(
            request=SimpleNamespace(), db=SimpleNamespace()
        )
    assert missing_user.value.status_code == 401

    async def _inactive_user(_db, _token):
        return SimpleNamespace(is_active=False)

    monkeypatch.setattr(auth, "_get_user_from_token", _inactive_user)
    with pytest.raises(HTTPException) as inactive_user:
        await auth.get_current_active_user(
            request=SimpleNamespace(), db=SimpleNamespace()
        )
    assert inactive_user.value.status_code == 401


@pytest.mark.asyncio
async def test_set_rotation_creates_schedule_with_sanitized_values():
    from app.api.routes import rotation

    ar_content = SimpleNamespace(id=41, company_id=1)
    db = _FakeDb(
        get_map={(rotation.ARContent, 41): ar_content},
        execute_results=[_video_ids_result([12, 5, 7]), _FakeScalarOneOrNoneResult(None)],
    )

    result = await rotation.set_rotation(
        41,
        {
            "rotation_type": "fixed",
            "default_video_id": "12",
            "video_sequence": ["5", "7"],
            "is_active": "false",
        },
        current_user=SimpleNamespace(is_active=True, is_super_admin=True),
        db=db,
    )

    assert result == {"id": 301, "status": "created"}
    assert db.added is not None
    assert db.added.ar_content_id == 41
    assert db.added.default_video_id == 12
    assert db.added.video_sequence == [5, 7]
    assert db.added.is_active is False
    assert db.commit_calls == 1
    assert db.refresh_calls == 1


@pytest.mark.asyncio
async def test_set_rotation_updates_existing_schedule():
    from app.api.routes import rotation

    existing = SimpleNamespace(id=8, rotation_type="fixed", current_index=0, is_active=True, ar_content_id=41)
    ar_content = SimpleNamespace(id=41, company_id=1)
    db = _FakeDb(get_map={(rotation.ARContent, 41): ar_content}, execute_results=[_FakeScalarOneOrNoneResult(existing)])

    result = await rotation.set_rotation(
        41,
        {"current_index": "4", "is_active": "false", "ignored_field": "x"},
        current_user=SimpleNamespace(is_active=True, is_super_admin=True),
        db=db,
    )

    assert result == {"id": 8, "status": "updated"}
    assert existing.current_index == 4
    assert existing.is_active is False
    assert not hasattr(existing, "ignored_field")


@pytest.mark.asyncio
async def test_update_rotation_requires_existing_schedule():
    from app.api.routes import rotation

    with pytest.raises(HTTPException) as exc_info:
        await rotation.update_rotation(
            99,
            {"rotation_type": "random"},
            current_user=SimpleNamespace(is_active=True, is_super_admin=True),
            db=_FakeDb(),
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Rotation schedule not found"


@pytest.mark.asyncio
async def test_delete_rotation_deletes_existing_schedule():
    from app.api.routes import rotation

    sched = SimpleNamespace(id=12, ar_content_id=41)
    ar_content = SimpleNamespace(id=41, company_id=1)
    db = _FakeDb(get_map={(rotation.VideoRotationSchedule, 12): sched, (rotation.ARContent, 41): ar_content})

    result = await rotation.delete_rotation(12, current_user=SimpleNamespace(is_active=True, is_super_admin=True), db=db)

    assert result == {"status": "deleted"}
    assert db.deleted is sched
    assert db.commit_calls == 1


@pytest.mark.asyncio
async def test_set_rotation_sequence_validates_non_empty_list():
    from app.api.routes import rotation

    with pytest.raises(HTTPException) as exc_info:
        await rotation.set_rotation_sequence(
            5,
            {"video_sequence": []},
            current_user=SimpleNamespace(is_active=True, is_super_admin=True),
            db=_FakeDb(get_map={(rotation.ARContent, 5): SimpleNamespace(id=5, company_id=1)}),
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "video_sequence must be a non-empty array of video IDs"


@pytest.mark.asyncio
async def test_set_rotation_sequence_creates_schedule_when_missing():
    from app.api.routes import rotation

    ar_content = SimpleNamespace(id=77, company_id=1)
    db = _FakeDb(
        get_map={(rotation.ARContent, 77): ar_content},
        execute_results=[_video_ids_result([3, 4]), _FakeScalarsResult([])],
    )

    result = await rotation.set_rotation_sequence(
        77,
        {"video_sequence": ["3", "4"]},
        current_user=SimpleNamespace(is_active=True, is_super_admin=True),
        db=db,
    )

    assert result == {"status": "sequence_set", "count": 2}
    assert db.added is not None
    assert db.added.ar_content_id == 77
    assert db.added.rotation_type == "daily_cycle"
    assert db.added.video_sequence == [3, 4]
    assert db.commit_calls == 1


@pytest.mark.asyncio
async def test_rotation_calendar_rejects_invalid_month():
    from app.api.routes import rotation

    with pytest.raises(HTTPException) as exc_info:
        await rotation.rotation_calendar(
            5,
            month="2025-13",
            current_user=SimpleNamespace(is_active=True, is_super_admin=True),
            db=_FakeDb(get_map={(rotation.ARContent, 5): SimpleNamespace(id=5, company_id=1)}),
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "month must be YYYY-MM"


@pytest.mark.asyncio
async def test_rotation_calendar_prefers_scheduled_video_then_sequence():
    from app.api.routes import rotation

    january_second = datetime(2025, 1, 2)
    vids = [
        SimpleNamespace(id=10, filename="Promo", rotation_order=1, ar_content_id=5, is_active=True, subscription_end=None),
        SimpleNamespace(id=20, filename="Loop A", rotation_order=2, ar_content_id=5, is_active=True, subscription_end=None),
        SimpleNamespace(id=30, filename="Loop B", rotation_order=3, ar_content_id=5, is_active=True, subscription_end=None),
    ]
    windows = [
        SimpleNamespace(
            video_id=10,
            start_time=january_second,
            end_time=january_second,
            status="active",
        )
    ]
    sched = SimpleNamespace(
        rotation_type="daily_cycle",
        default_video_id=None,
        date_rules=[],
        video_sequence=[20, 30],
        random_seed=None,
        is_active=True,
    )
    ar_content = SimpleNamespace(id=5, company_id=1, active_video_id=None)
    db = _FakeDb(
        get_map={(rotation.ARContent, 5): ar_content},
        execute_results=[
            _FakeScalarsResult(vids),
            _FakeScalarsResult(windows),
            _FakeScalarsResult([sched]),
        ]
    )

    result = await rotation.rotation_calendar(
        5,
        month="2025-01",
        current_user=SimpleNamespace(is_active=True, is_super_admin=True),
        db=db,
    )

    assert result["month"] == "2025-01"
    assert len(result["days"]) == 31
    assert result["days"][0] == {
        "date": "2025-01-01", "video_id": 20, "title": "Loop A", "source": "rotation_rule",
    }
    assert result["days"][1] == {
        "date": "2025-01-02", "video_id": 10, "title": "Promo", "source": "schedule",
    }
    assert result["days"][2] == {
        "date": "2025-01-03", "video_id": 20, "title": "Loop A", "source": "rotation_rule",
    }


@pytest.mark.asyncio
async def test_rotation_calendar_date_rule_overrides_cycle():
    from app.api.routes import rotation

    vids = [
        SimpleNamespace(id=10, filename="Loop A", is_active=True, subscription_end=None),
        SimpleNamespace(id=20, filename="Loop B", is_active=True, subscription_end=None),
        SimpleNamespace(id=30, filename="Holiday", is_active=True, subscription_end=None),
    ]
    sched = SimpleNamespace(
        rotation_type="daily_cycle",
        default_video_id=None,
        date_rules=[{"date": "2025-01-05", "video_id": 30, "recurring": False}],
        video_sequence=[10, 20, 30],
        random_seed=None,
        is_active=True,
    )
    db = _FakeDb(
        get_map={
            (rotation.ARContent, 5): SimpleNamespace(
                id=5, company_id=1, active_video_id=None
            )
        },
        execute_results=[
            _FakeScalarsResult(vids),
            _FakeScalarsResult([]),
            _FakeScalarsResult([sched]),
        ],
    )

    result = await rotation.rotation_calendar(
        5,
        month="2025-01",
        current_user=SimpleNamespace(is_active=True, is_super_admin=True),
        db=db,
    )

    assert result["days"][4] == {
        "date": "2025-01-05", "video_id": 30, "title": "Holiday", "source": "date_rule",
    }


class _FakeScalarOneOrNoneResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _FakeScalars:
    def __init__(self, values):
        self._values = list(values)

    def all(self):
        return list(self._values)

    def first(self):
        return self._values[0] if self._values else None


class _FakeScalarsResult:
    def __init__(self, values):
        self._values = list(values)

    def scalars(self):
        return _FakeScalars(self._values)


class _FakeDb:
    def __init__(self, get_map=None, execute_results=None):
        self.get_map = get_map or {}
        self.execute_results = list(execute_results or [])
        self.added = None
        self.deleted = None
        self.commit_calls = 0
        self.refresh_calls = 0

    async def get(self, model, pk):
        return self.get_map.get((model, pk))

    async def execute(self, _stmt):
        return self.execute_results.pop(0)

    def add(self, obj):
        if getattr(obj, "id", None) is None:
            obj.id = 301
        self.added = obj

    async def flush(self):
        return None

    async def delete(self, obj):
        self.deleted = obj

    async def commit(self):
        self.commit_calls += 1

    async def refresh(self, _obj):
        self.refresh_calls += 1
