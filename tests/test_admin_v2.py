from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Request
from sqlalchemy import false

from app.schemas.settings import (
    APISettings,
    ARSettings,
    AllSettings,
    BackupSettings,
    GeneralSettings,
    IntegrationSettings,
    NotificationSettings,
    SecuritySettings,
    StorageSettings,
)


def _settings(**notification_overrides) -> AllSettings:
    return AllSettings(
        general=GeneralSettings(),
        security=SecuritySettings(),
        storage=StorageSettings(),
        notifications=NotificationSettings(**notification_overrides),
        api=APISettings(),
        integrations=IntegrationSettings(),
        ar=ARSettings(),
        backup=BackupSettings(),
    )


def _request(path: str = "/admin-v2/settings") -> Request:
    request = Request(
        {
            "type": "http",
            "method": "PUT",
            "path": path,
            "headers": [],
            "query_string": b"",
            "scheme": "https",
            "server": ("testserver", 443),
            "client": ("127.0.0.1", 12345),
        }
    )
    request.scope["session"] = {}
    request.state.locale = "ru"
    return request


def test_admin_v2_routes_are_mounted_before_spa_fallback():
    from app.main import DEFAULT_JSON_RESPONSE, app
    from fastapi.responses import JSONResponse, ORJSONResponse

    paths = set(app.openapi()["paths"])

    assert "/api/admin-v2/bootstrap" in paths
    assert "/api/admin-v2/dashboard" in paths
    assert "/api/admin-v2/analytics" in paths
    assert "/api/admin-v2/settings/{section}" in paths
    assert any(getattr(route, "path", None) == "/admin-v2/{path:path}" for route in app.routes)
    assert DEFAULT_JSON_RESPONSE in {JSONResponse, ORJSONResponse}


@pytest.mark.asyncio
async def test_admin_v2_bootstrap_rejects_guest_through_real_asgi_stack():
    import httpx

    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/api/admin-v2/bootstrap")

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_admin_v2_disabled_flag_hides_spa_and_api(monkeypatch):
    import httpx

    from app.api.routes.auth import get_current_active_user
    from app.core.config import settings
    from app.main import app

    monkeypatch.setattr(settings, "ADMIN_V2_ENABLED", False)

    async def fake_admin():
        return SimpleNamespace(
            id=1,
            email="admin@example.test",
            full_name="Admin",
            role="admin",
            company_id=1,
            is_super_admin=True,
            is_active=True,
        )

    app.dependency_overrides[get_current_active_user] = fake_admin
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            spa = await client.get("/admin-v2/")
            bootstrap = await client.get("/api/admin-v2/bootstrap")
    finally:
        app.dependency_overrides.pop(get_current_active_user, None)

    assert spa.status_code == 404
    assert bootstrap.status_code == 404


@pytest.mark.asyncio
async def test_admin_v2_validation_returns_422_through_real_asgi_stack():
    import httpx

    from app.api.routes.auth import get_current_active_user
    from app.main import app

    async def fake_user():
        return SimpleNamespace(
            id=7,
            email="viewer@example.test",
            full_name="Viewer",
            role="user",
            company_id=5,
            is_super_admin=False,
            is_active=True,
        )

    app.dependency_overrides[get_current_active_user] = fake_user
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.get("/api/admin-v2/analytics?days=1")
    finally:
        app.dependency_overrides.pop(get_current_active_user, None)

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_viewer_mutation_returns_403_through_real_asgi_stack():
    import httpx

    from app.api.routes.auth import get_current_active_user
    from app.main import app

    async def fake_viewer():
        return SimpleNamespace(
            id=7,
            email="viewer@example.test",
            full_name="Viewer",
            role="user",
            company_id=5,
            is_super_admin=False,
            is_active=True,
        )

    app.dependency_overrides[get_current_active_user] = fake_viewer
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.post(
                "/api/projects",
                json={"company_id": 5, "name": "Forbidden viewer mutation"},
            )
    finally:
        app.dependency_overrides.pop(get_current_active_user, None)

    assert response.status_code == 403
    assert response.json()["detail"] == "Permission required: project.manage"


def test_login_next_only_accepts_local_admin_destinations():
    from app.html.routes.auth import _safe_login_next

    assert _safe_login_next("/admin-v2/content/17?tab=video") == "/admin-v2/content/17?tab=video"
    assert _safe_login_next("/admin/projects") == "/admin/projects"
    assert _safe_login_next("https://evil.example/admin-v2") == "/admin"
    assert _safe_login_next("//evil.example/admin-v2") == "/admin"
    assert _safe_login_next("/view/public") == "/admin"


@pytest.mark.asyncio
async def test_settings_response_redacts_stored_credentials(monkeypatch):
    from app.api.routes import admin_v2

    async def fake_get_all_settings(_service):
        return _settings(smtp_password="smtp-secret", telegram_bot_token="telegram-secret")

    monkeypatch.setattr(admin_v2.SettingsService, "get_all_settings", fake_get_all_settings)
    result = await admin_v2.read_settings(current_user=SimpleNamespace(is_super_admin=True), db=object())

    notifications = result["notifications"]
    assert notifications["has_smtp_password"] is True
    assert notifications["has_telegram_bot_token"] is True
    assert notifications["smtp_password"] is None
    assert notifications["telegram_bot_token"] is None
    assert "smtp-secret" not in str(result)
    assert "telegram-secret" not in str(result)


@pytest.mark.asyncio
async def test_notification_update_keeps_omitted_secrets_write_only(monkeypatch):
    from app.api.routes import admin_v2

    captured = {}

    class FakeSettingsService:
        def __init__(self, _db):
            pass

        async def get_all_settings(self):
            return _settings(smtp_password="smtp-secret", telegram_bot_token="telegram-secret")

        async def update_notification_settings(self, settings):
            captured["settings"] = settings
            return settings

    monkeypatch.setattr(admin_v2, "SettingsService", FakeSettingsService)
    payload = NotificationSettings().model_dump()
    payload["smtp_password"] = ""
    payload["telegram_bot_token"] = None

    result = await admin_v2.update_settings(
        section="notifications",
        payload=payload,
        request=_request(),
        current_user=SimpleNamespace(is_super_admin=True),
        db=object(),
    )

    assert captured["settings"].smtp_password == "smtp-secret"
    assert captured["settings"].telegram_bot_token == "telegram-secret"
    assert result["settings"]["smtp_password"] is None
    assert result["settings"]["telegram_bot_token"] is None


@pytest.mark.asyncio
async def test_backup_update_rejects_empty_retention_ladder(monkeypatch):
    from app.api.routes import admin_v2

    class FakeSettingsService:
        def __init__(self, _db):
            pass

        async def get_all_settings(self):
            return _settings()

    monkeypatch.setattr(admin_v2, "SettingsService", FakeSettingsService)
    payload = BackupSettings(
        backup_keep_daily=0,
        backup_keep_weekly=0,
        backup_keep_monthly=0,
        backup_keep_yearly=0,
    ).model_dump()

    with pytest.raises(HTTPException) as error:
        await admin_v2.update_settings(
            section="backup",
            payload=payload,
            request=_request(),
            current_user=SimpleNamespace(is_super_admin=True),
            db=object(),
        )

    assert error.value.status_code == 422


def test_tenant_condition_fails_closed_without_company():
    from app.api.routes.admin_v2 import _tenant_condition
    from app.models.ar_content import ARContent

    condition = _tenant_condition(SimpleNamespace(is_super_admin=False, company_id=None), ARContent)
    assert condition.compare(false())



class _FakeRows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows

    def mappings(self):
        return self


class _CapturingDb:
    """Capture generated SQL while returning predictable rows."""

    def __init__(self, rows=()):
        self.statements = []
        self.rows = list(rows)

    async def execute(self, statement):
        self.statements.append(statement)
        return _FakeRows(self.rows)


def _sql(statement) -> str:
    return str(statement.compile(compile_kwargs={"literal_binds": True}))


def test_company_scope_fails_closed_without_company():
    from app.api.routes.admin_v2 import _company_scope

    condition = _company_scope(SimpleNamespace(is_super_admin=False, company_id=None))
    assert condition.compare(false())


@pytest.mark.asyncio
async def test_company_options_are_tenant_scoped():
    from app.api.routes import admin_v2

    db = _CapturingDb([(7, "Seven", "active")])
    result = await admin_v2.company_options(
        current_user=SimpleNamespace(is_super_admin=False, company_id=7), db=db
    )

    assert result["items"] == [{"id": 7, "name": "Seven", "label": "Seven", "status": "active"}]
    assert "companies.id = 7" in _sql(db.statements[0])


@pytest.mark.asyncio
async def test_project_options_scope_both_tenant_and_requested_company():
    from app.api.routes import admin_v2

    db = _CapturingDb()
    await admin_v2.project_options(
        company_id=99,
        current_user=SimpleNamespace(is_super_admin=False, company_id=7),
        db=db,
    )

    sql = _sql(db.statements[0])
    assert "projects.company_id = 7" in sql
    assert "projects.company_id = 99" in sql


@pytest.mark.asyncio
async def test_global_search_short_query_does_not_hit_database():
    from app.api.routes import admin_v2

    db = _CapturingDb()
    result = await admin_v2.global_search(
        q=" a ", current_user=SimpleNamespace(is_super_admin=True), db=db
    )

    assert result == {"query": "a", "companies": [], "projects": [], "content": []}
    assert db.statements == []


class _QueueDb:
    def __init__(self, values):
        self.values = list(values)
        self.statements = []

    async def execute(self, statement):
        self.statements.append(statement)
        value = self.values.pop(0)
        return SimpleNamespace(scalar_one_or_none=lambda: value)


@pytest.mark.asyncio
async def test_rotation_read_fails_closed_for_foreign_tenant():
    from app.api.routes import admin_v2

    db = _QueueDb([None])
    with pytest.raises(HTTPException) as error:
        await admin_v2.ar_content_rotation(
            content_id=42,
            current_user=SimpleNamespace(is_super_admin=False, company_id=7),
            db=db,
        )

    assert error.value.status_code == 404
    assert "ar_content.company_id = 7" in _sql(db.statements[0])


@pytest.mark.asyncio
async def test_rotation_read_serializes_schedule_for_owner():
    from app.api.routes import admin_v2

    schedule = SimpleNamespace(
        id=9,
        rotation_type="daily_cycle",
        default_video_id=3,
        date_rules=[],
        video_sequence=[3, 4],
        current_index=1,
        random_seed=None,
        no_repeat_days=2,
        cron_expression=None,
        time_of_day=None,
        day_of_week=None,
        day_of_month=None,
        is_active=True,
        next_change_at=None,
        last_changed_at=None,
        notify_before_expiry_days=5,
    )
    result = await admin_v2.ar_content_rotation(
        content_id=42,
        current_user=SimpleNamespace(is_super_admin=True),
        db=_QueueDb([42, schedule]),
    )

    assert result["schedule"]["video_sequence"] == [3, 4]
    assert result["schedule"]["notify_before_expiry_days"] == 5
    assert result["schedule"]["is_active"] is True


class _AnalyticsDb:
    def __init__(self, results):
        self.results = list(results)
        self.statements = []

    @property
    def bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

    async def execute(self, statement):
        self.statements.append(statement)
        return self.results.pop(0)


def _result_rows(values):
    return SimpleNamespace(
        mappings=lambda: SimpleNamespace(all=lambda: values),
        all=lambda: values,
    )


@pytest.mark.asyncio
async def test_admin_v2_analytics_fills_daily_gaps_and_scopes_tenant():
    from app.api.routes import admin_v2

    today = datetime.now(timezone.utc).date().isoformat()
    db = _AnalyticsDb([
        SimpleNamespace(one=lambda: SimpleNamespace(
            views=2, unique_sessions=2, avg_duration=10, video_plays=1,
        )),
        _result_rows([{"day": today, "views": 2}]),
        _result_rows([{"name": "desktop", "value": 2}]),
        _result_rows([{"name": "Chrome", "value": 2}]),
        _result_rows([]),
        _result_rows([{"id": 7, "views": 2, "sessions": 2, "avg_duration": 10, "video_plays": 1}]),
        _result_rows([{
            "id": 3, "order_number": "AR-3", "thumbnail_url": None,
            "photo_url": None, "company_id": 7, "company_name": "Seven", "views": 2,
        }]),
        _result_rows([(7, "Seven")]),
    ])

    result = await admin_v2.analytics(
        days=7,
        current_user=SimpleNamespace(is_super_admin=False, company_id=7),
        db=db,
    )

    assert result["days"] == 7
    assert [point["day"] for point in result["daily"]][-1] == today
    assert result["daily"][-1]["views"] == 2
    assert all(point["views"] == 0 for point in result["daily"][:-1])
    assert result["companies"] == [{
        "id": 7, "name": "Seven", "views": 2, "sessions": 2,
        "avg_duration": 10, "video_rate": 50.0,
    }]
    assert result["top_content"][0]["company_name"] == "Seven"
    assert all("ar_view_sessions.company_id = 7" in _sql(stmt) for stmt in db.statements[:7])


@pytest.mark.asyncio
async def test_admin_v2_analytics_top_content_fallback_is_tenant_scoped():
    from app.api.routes import admin_v2

    db = _AnalyticsDb([
        SimpleNamespace(one=lambda: SimpleNamespace(
            views=0, unique_sessions=0, avg_duration=0, video_plays=0,
        )),
        _result_rows([]),
        _result_rows([]),
        _result_rows([]),
        _result_rows([]),
        _result_rows([]),
        _result_rows([]),
        _result_rows([{
            "id": 4, "order_number": "AR-4", "thumbnail_url": None,
            "photo_url": None, "company_id": 7, "company_name": None, "views": 9,
        }]),
    ])

    result = await admin_v2.analytics(
        days=7,
        current_user=SimpleNamespace(is_super_admin=False, company_id=7),
        db=db,
    )

    assert result["summary"]["views"] == 0
    assert result["top_content"][0]["order_number"] == "AR-4"
    assert "ar_content.company_id = 7" in _sql(db.statements[-1])


@pytest.mark.asyncio
async def test_admin_v2_analytics_window_matches_daily_chart(monkeypatch):
    from app.api.routes import admin_v2

    class _FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 25, 15, 30, 0)

    monkeypatch.setattr(admin_v2, "datetime", _FixedDateTime)
    db = _AnalyticsDb([
        SimpleNamespace(one=lambda: SimpleNamespace(
            views=0, unique_sessions=0, avg_duration=0, video_plays=0,
        )),
        *[_result_rows([]) for _ in range(7)],
    ])

    result = await admin_v2.analytics(
        days=7,
        current_user=SimpleNamespace(is_super_admin=True),
        db=db,
    )

    assert result["generated_at"] == "2026-11-25T15:30:00"
    assert [point["day"] for point in result["daily"]] == [
        "2026-11-19", "2026-11-20", "2026-11-21", "2026-11-22",
        "2026-11-23", "2026-11-24", "2026-11-25",
    ]
    assert "ar_view_sessions.created_at >= '2026-11-19 00:00:00'" in _sql(db.statements[0])
