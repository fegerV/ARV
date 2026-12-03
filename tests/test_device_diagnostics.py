"""Device compatibility diagnostics: contract, dedupe and aggregation."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Request
from pydantic import ValidationError

from app.api.routes import admin_v2, analytics
from app.schemas.settings import GeneralSettings


def test_diagnostic_payload_rejects_unknown_states():
    from app.api.routes.analytics import DeviceDiagnosticPayload

    with pytest.raises(ValidationError):
        DeviceDiagnosticPayload(
            event_id="e-1", installation_id="i-1",
            arcore_check="SUPPORTED_MAYBE",
        )


def test_diagnostic_payload_ignores_forbidden_identifiers():
    from app.api.routes.analytics import DeviceDiagnosticPayload

    payload = DeviceDiagnosticPayload(
        event_id="event-0002", installation_id="install-0002",
        imei="123456", android_id="secret",  # type: ignore[arg-type]
    )
    assert "imei" not in payload.model_dump()
    assert "android_id" not in payload.model_dump()


@pytest.mark.asyncio
async def test_duplicate_event_id_is_idempotent():
    class _Db:
        def __init__(self):
            self.added = []

        async def execute(self, _stmt):
            return SimpleNamespace(scalar_one_or_none=lambda: 7)

        def add(self, obj):
            self.added.append(obj)

        async def commit(self):
            pass

    db = _Db()
    request = Request(
        {
            "type": "http", "method": "POST", "path": "/api/analytics/mobile/device-diagnostics",
            "headers": [], "query_string": b"", "scheme": "http",
            "server": ("testserver", 80), "client": ("127.0.0.1", 12345),
        }
    )
    result = await analytics.record_device_diagnostic(
        analytics.DeviceDiagnosticPayload(event_id="event-0003", installation_id="install-0003"),
        request,
        db,
    )
    assert result["status"] == "duplicate"
    assert db.added == []


@pytest.mark.asyncio
async def test_device_compatibility_uses_latest_check_and_sql_aggregation():
    from datetime import datetime, timedelta
    from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
    from app.models.device_diagnostic import DeviceDiagnostic
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(DeviceDiagnostic.__table__.create)
    try:
        async with AsyncSession(engine) as db:
            checks = [("a", "UNKNOWN_CHECKING"), ("a", "SUPPORTED_INSTALLED"),
                      ("b", "UNSUPPORTED_DEVICE_NOT_CAPABLE"), ("c", "UNKNOWN_TIMED_OUT")]
            for index, (installation, state) in enumerate(checks):
                db.add(DeviceDiagnostic(event_id=str(index), installation_id=installation,
                    event_type="arcore_check", arcore_check=state, device_model="Pixel",
                    app_version="1.1.1", android_version="14", created_at=datetime.utcnow()+timedelta(seconds=index)))
            await db.commit()
            result = await admin_v2.device_compatibility(days=30,
                current_user=SimpleNamespace(is_super_admin=True), db=db)
            assert result["events_total"] == 4
            assert result["installations_total"] == 3
            assert result["checked_installations"] == sum(result["by_state"].values()) == 3
            assert result["by_state"]["UNKNOWN_CHECKING"] == 0
            assert result["historical_check_events"]["UNKNOWN_CHECKING"] == 1
            assert result["supported_installations"] == 1
            assert result["support_denominator"] == 2
            assert result["supported_percent"] == 50.0
            filtered = await admin_v2.device_compatibility(days=30,
                current_user=SimpleNamespace(is_super_admin=True), db=db, app_version="absent")
            assert filtered["events_total"] == 0
    finally:
        await engine.dispose()


def test_global_diagnostics_require_super_admin():
    route = next(route for route in admin_v2.router.routes if route.path == "/analytics/device-compatibility")
    assert any(dep.call is admin_v2.require_super_admin for dep in route.dependant.dependencies)
