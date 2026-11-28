import hashlib
import hmac
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi import Request as _FastAPIRequest


def _mock_request():
    scope = {
        "type": "http",
        "method": "POST",
        "headers": [],
        "query_string": b"",
        "path": "/",
        "scheme": "http",
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }
    return _FastAPIRequest(scope=scope)


def _mock_user():
    # Analytics overview aggregates across the whole platform, so the fixture
    # is a super admin. Tenant-scoped denial is covered by
    # tests/test_security_fixes.py and tests/test_idor_security.py.
    return SimpleNamespace(id=1, email="test@example.com", is_active=True, is_super_admin=True, company_id=None)


@pytest.mark.asyncio
async def test_analytics_overview_uses_distinct_fallback_when_needed(monkeypatch):
    from app.api.routes import analytics

    monkeypatch.setattr(analytics, "compute_storage_used_gb", lambda: 1.5)
    monkeypatch.setattr(analytics, "compute_uptime", lambda: 720.5)

    db = _FakeDb(
        execute_results=[
            _FakeScalarResult(120),
            RuntimeError("sqlite distinct unsupported"),
            _FakeScalarResult(45),
            _FakeScalarResult(7),
            _FakeScalarResult(3),
            _FakeScalarResult(11),
        ]
    )

    result = await analytics.analytics_overview(request=_mock_request(), db=db, current_user=_mock_user())

    assert result == {
        "total_views": 120,
        "unique_sessions": 45,
        "active_content": 7,
        "storage_used_gb": 1.5,
        "active_companies": 3,
        "active_projects": 11,
        "revenue": 0.0,
        "uptime": 720.5,
    }


@pytest.mark.asyncio
async def test_analytics_summary_delegates_to_overview():
    from app.api.routes import analytics

    db = _FakeDb(
        execute_results=[
            _FakeScalarResult(1),
            _FakeScalarResult(1),
            _FakeScalarResult(1),
            _FakeScalarResult(1),
            _FakeScalarResult(1),
        ]
    )

    result = await analytics.analytics_summary(request=_mock_request(), db=db, current_user=_mock_user())

    assert result["total_views"] == 1
    assert result["unique_sessions"] == 1


@pytest.mark.asyncio
async def test_company_and_project_analytics_return_30_day_views():
    from app.api.routes import analytics

    company_db = _FakeDb(execute_results=[_FakeScalarResult(8)])
    project = SimpleNamespace(id=9, company_id=1)
    project_db = _FakeDb(execute_results=[_FakeScalarResult(5)], get_map={analytics.Project: project})

    company_result = await analytics.analytics_company(4, request=_mock_request(), db=company_db, current_user=_mock_user())
    project = SimpleNamespace(id=9, company_id=1)
    project_result = await analytics.analytics_project(9, request=_mock_request(), db=project_db, current_user=_mock_user())

    assert company_result == {"company_id": 4, "views_30_days": 8}
    assert project_result == {"project_id": 9, "views_30_days": 5}


@pytest.mark.asyncio
async def test_analytics_content_returns_30_day_views():
    from app.api.routes import analytics

    db = _FakeDb(execute_results=[_FakeScalarResult(12)], get_map={analytics.ARContent: SimpleNamespace(id=77, company_id=1)})

    result = await analytics.analytics_content(77, request=_mock_request(), db=db, current_user=_mock_user())

    assert result == {"ar_content_id": 77, "views_30_days": 12}


@pytest.mark.asyncio
async def test_analytics_content_alias_delegates_to_same_payload():
    from app.api.routes import analytics

    db = _FakeDb(execute_results=[_FakeScalarResult(9)], get_map={analytics.ARContent: SimpleNamespace(id=21, company_id=1)})

    result = await analytics.analytics_content_alias(21, request=_mock_request(), db=db, current_user=_mock_user())

    assert result == {"ar_content_id": 21, "views_30_days": 9}


@pytest.mark.asyncio
async def test_track_ar_session_requires_valid_uuid_session_id():
    from app.api.routes import analytics

    payload = {"ar_content_unique_id": str(uuid4()), "session_id": "not-a-uuid"}

    with pytest.raises(HTTPException) as exc_info:
        await analytics.track_ar_session(payload, _mock_request(), _FakeDb())

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "session_id must be UUID"


@pytest.mark.asyncio
async def test_track_ar_session_persists_session_for_found_content():
    from app.api.routes import analytics

    unique_id = str(uuid4())
    session_id = str(uuid4())
    ar_content = SimpleNamespace(id=15, project_id=3, company_id=2)
    db = _FakeDb(execute_results=[_FakeScalarOneOrNoneResult(ar_content)])

    result = await analytics.track_ar_session(
        {
            "ar_content_unique_id": unique_id,
            "session_id": session_id,
            "device_type": "mobile",
            "video_played": True,
        },
        _mock_request(),
        db,
    )

    assert result == {"status": "tracked", "session_id": session_id}
    assert db.added is not None
    assert db.added.ar_content_id == 15
    assert db.added.project_id == 3
    assert db.added.company_id == 2
    assert db.commit_calls == 1


@pytest.mark.asyncio
async def test_mobile_session_start_is_idempotent_for_existing_session():
    from app.api.routes import analytics

    unique_id = str(uuid4())
    session_id = str(uuid4())
    ar_content = SimpleNamespace(id=15, project_id=3, company_id=2)
    existing_session = SimpleNamespace(session_id=session_id)
    db = _FakeDb(
        execute_results=[
            _FakeScalarOneOrNoneResult(ar_content),
            _FakeScalarOneOrNoneResult(existing_session),
        ]
    )

    result = await analytics.mobile_session_start(
        {"ar_content_unique_id": unique_id, "session_id": session_id},
        _mock_request(),
        db,
    )

    assert result == {"status": "exists", "session_id": session_id}
    assert db.added is None
    assert db.commit_calls == 0


@pytest.mark.asyncio
async def test_mobile_analytics_update_updates_existing_session():
    from app.api.routes import analytics

    session_id = str(uuid4())
    session = SimpleNamespace(duration_seconds=None, tracking_quality=None, video_played=False)
    db = _FakeDb(execute_results=[_FakeScalarOneOrNoneResult(session)])

    result = await analytics.mobile_analytics_update(
        {
            "session_id": session_id,
            "duration_seconds": 42,
            "tracking_quality": "good",
            "video_played": True,
        },
        _mock_request(),
        db,
    )

    assert result == {"status": "updated", "session_id": session_id}
    assert session.duration_seconds == 42
    assert session.tracking_quality == "good"
    assert session.video_played is True
    assert db.commit_calls == 1


@pytest.mark.asyncio
async def test_ar_diagnostic_event_returns_ok():
    from app.api.routes import analytics

    result = await analytics.ar_diagnostic_event(
        {"event": "mindar_start", "duration_ms": 1200}, _mock_request()
    )

    assert result == {"status": "ok"}


def _signed_event_request(signature: str | None) -> _FastAPIRequest:
    body = b'{"event_type": "qr_open"}'
    headers = [(b"content-type", b"application/json")]
    if signature:
        headers.append((b"x-arv-event-signature", signature.encode()))
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/mobile/events",
        "headers": headers,
        "query_string": b"",
        "scheme": "http",
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return _FastAPIRequest(scope, receive)


@pytest.mark.asyncio
async def test_mobile_events_signature_is_opt_in(monkeypatch):
    from app.api.routes import analytics

    monkeypatch.setattr(analytics.settings, "ANALYTICS_REQUIRE_SIGNED_EVENTS", True)

    with pytest.raises(HTTPException) as exc_info:
        await analytics.mobile_analytics_event(
            {"event_type": "qr_open"}, _signed_event_request(None), _FakeDb()
        )
    assert exc_info.value.status_code == 401

    secret = analytics.settings.SECRET_KEY.encode()
    raw = b'{"event_type": "qr_open"}'
    valid = hmac.new(secret, raw, hashlib.sha256).hexdigest()
    with pytest.raises(HTTPException) as exc_info:
        await analytics.mobile_analytics_event(
            {"event_type": "not_a_real_event"}, _signed_event_request(valid), _FakeDb()
        )
    # A correct signature passes the gate; the bad event_type is then rejected.
    assert exc_info.value.status_code == 400


@pytest.mark.asyncio
async def test_mobile_events_accept_vportal_events_and_dedupe_event_id():
    from app.api.routes import analytics

    event_id = str(uuid4())
    ar_content = SimpleNamespace(id=21, project_id=3, company_id=2)
    db = _FakeDb(execute_results=[
        _FakeScalarOneOrNoneResult(None),  # no prior event_id
        _FakeScalarOneOrNoneResult(ar_content),
    ])

    result = await analytics.mobile_analytics_event(
        {
            "event_id": event_id,
            "event_type": "offline_playback_started",
            "ar_content_unique_id": str(uuid4()),
        },
        _mock_request(),
        db,
    )
    assert result["status"] == "recorded"
    assert db.added.event_type == "offline_playback_started"
    assert db.added.event_id == event_id

    db = _FakeDb(execute_results=[_FakeScalarOneOrNoneResult(7)])
    duplicate = await analytics.mobile_analytics_event(
        {"event_id": event_id, "event_type": "offline_playback_started"},
        _mock_request(),
        db,
    )
    assert duplicate["status"] == "duplicate"
    assert db.added is None


@pytest.mark.asyncio
async def test_mobile_events_record_distinct_stage_without_new_session():
    from app.api.routes import analytics

    session_id = str(uuid4())
    ar_content = SimpleNamespace(id=15, project_id=3, company_id=2)
    session = SimpleNamespace(video_played=False)
    db = _FakeDb(execute_results=[
        _FakeScalarOneOrNoneResult(ar_content),
        _FakeScalarOneOrNoneResult(session),
    ])

    result = await analytics.mobile_analytics_event(
        {
            "event_type": "marker_detected",
            "ar_content_unique_id": str(uuid4()),
            "session_id": session_id,
            "recognition_confidence": 0.91,
        },
        _mock_request(),
        db,
    )

    assert result == {"status": "recorded", "event_type": "marker_detected", "session_id": session_id}
    assert db.added.event_type == "marker_detected"
    assert db.added.session_id == session_id
    assert db.added.data["recognition_confidence"] == 0.91
    # A stage event never creates an ARViewSession (unique visitor counter).
    assert not isinstance(db.added, analytics.ARViewSession)
    assert session.video_played is False


@pytest.mark.asyncio
async def test_mobile_events_reject_unknown_event_type():
    from app.api.routes import analytics

    with pytest.raises(HTTPException) as exc_info:
        await analytics.mobile_analytics_event(
            {"event_type": "api_call", "ar_content_unique_id": str(uuid4())},
            _mock_request(),
            _FakeDb(),
        )
    assert exc_info.value.status_code == 400


class _FakeScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar(self):
        return self._value


class _FakeScalarOneOrNoneResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _FakeDb:
    def __init__(self, execute_results=None, get_map=None):
        self.execute_results = list(execute_results or [])
        self.get_map = get_map or {}
        self.added = None
        self.commit_calls = 0

    async def execute(self, _stmt):
        result = self.execute_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    async def get(self, model, pk):
        for key, value in self.get_map.items():
            if key == model and getattr(value, 'id', None) == pk:
                return value
        return None

    def add(self, obj):
        self.added = obj

    async def commit(self):
        self.commit_calls += 1
