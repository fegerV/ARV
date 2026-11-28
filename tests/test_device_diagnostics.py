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
async def test_device_compatibility_counts_installations_not_events():
    def row(installation, check, model="Pixel", version="14", event="arcore_check"):
        return SimpleNamespace(
            installation_id=installation, arcore_check=check,
            device_model=model, android_version=version, app_version="1.1.0",
            event_type=event, arcore_session_result=None,
        )

    rows = [
        row("a", "SUPPORTED_INSTALLED"),
        row("a", "SUPPORTED_INSTALLED"),  # repeat check by same installation
        row("b", "UNSUPPORTED_DEVICE_NOT_CAPABLE"),
        row("c", "UNKNOWN_TIMED_OUT"),
    ]

    class _Db:
        async def execute(self, _stmt):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    result = await admin_v2.device_compatibility(
        days=30,
        current_user=SimpleNamespace(is_super_admin=True),
        db=_Db(),
    )
    assert result["events_total"] == 4
    assert result["installations_total"] == 3
    assert result["checked_installations"] == 3
    assert result["supported_installations"] == 1
    assert result["by_state"]["UNKNOWN_TIMED_OUT"] == 1
    assert result["by_state"]["UNSUPPORTED_DEVICE_NOT_CAPABLE"] == 1
