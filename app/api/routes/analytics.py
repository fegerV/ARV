import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
import os
import shutil
import structlog
import time
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, distinct, text

from app.core.config import settings
from app.core.database import get_db
from app.models.ar_view_session import ARViewSession
from app.models.analytics_event import AnalyticsEvent
from app.models.device_diagnostic import DeviceDiagnostic
from app.models.ar_content import ARContent
from app.models.project import Project
from app.models.company import Company
from app.models.user import User
from app.api.deps_authz import require_company_access
from app.api.routes.auth import get_current_active_user
from app.middleware.rate_limiter import rate_limit

router = APIRouter()

# Maximum accepted length for free-form string fields coming from the public
# (unauthenticated) AR viewer. Prevents unbounded rows / log-flooding.
_MAX_STR_FIELD = 512
_MAX_USER_AGENT = 512
_MAX_DURATION_SECONDS = 60 * 60 * 24  # 24h


def _utcnow_naive() -> datetime:
    """Return UTC now as naive datetime for DB comparisons."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _clean_str(value, max_len: int = _MAX_STR_FIELD) -> str | None:
    """Coerce an untrusted value to a bounded, stripped string (or ``None``)."""
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    value = value.strip()
    if not value:
        return None
    return value[:max_len]


def _clean_duration(value) -> int | None:
    """Coerce an untrusted duration to a non-negative int within sane bounds."""
    if value is None:
        return None
    try:
        duration = int(value)
    except (TypeError, ValueError):
        return None
    if duration < 0:
        return None
    return min(duration, _MAX_DURATION_SECONDS)


def compute_storage_used_gb() -> float:
    try:
        base_path = Path(settings.STORAGE_BASE_PATH)
        if not base_path.exists() or not base_path.is_dir():
            return 0.0
        usage = shutil.disk_usage(base_path)
        return round(usage.used / (1024 ** 3), 2)
    except OSError:
        return 0.0


def compute_uptime() -> float | None:
    try:
        import psutil
        boot_time = time.time() - psutil.boot_time()
        return round(boot_time / 3600, 1)
    except Exception:
        return None


@router.get("/overview")
async def analytics_overview(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    since = _utcnow_naive() - timedelta(days=30)

    company_filter = None
    if not getattr(current_user, 'is_super_admin', False):
        company_filter = getattr(current_user, 'company_id', None)
        if company_filter is None:
            raise HTTPException(status_code=403, detail="Access denied: user has no company assignment")

    total_views = await db.execute(
        select(func.count()).select_from(ARViewSession).where(ARViewSession.created_at >= since)
    )
    total_views_count = total_views.scalar() or 0

    if company_filter is not None:
        total_views = await db.execute(
            select(func.count()).select_from(ARViewSession).where(
                ARViewSession.created_at >= since,
                ARViewSession.company_id == company_filter,
            )
        )
        total_views_count = total_views.scalar() or 0

    try:
        unique_sessions = await db.execute(
            select(func.count(text('DISTINCT session_id'))).select_from(ARViewSession).where(ARViewSession.created_at >= since)
        )
    except Exception:
        unique_sessions = await db.execute(select(func.count(distinct(ARViewSession.session_id))).where(ARViewSession.created_at >= since))
    unique_sessions_count = unique_sessions.scalar() or 0

    if company_filter is not None:
        try:
            unique_sessions = await db.execute(
                select(func.count(text('DISTINCT session_id'))).select_from(ARViewSession).where(
                    ARViewSession.created_at >= since,
                    ARViewSession.company_id == company_filter,
                )
            )
        except Exception:
            unique_sessions = await db.execute(select(func.count(distinct(ARViewSession.session_id))).where(
                ARViewSession.created_at >= since,
                ARViewSession.company_id == company_filter,
            ))
        unique_sessions_count = unique_sessions.scalar() or 0

    active_content_stmt = select(func.count()).select_from(ARContent).where(ARContent.status == "active")
    if company_filter is not None:
        active_content_stmt = active_content_stmt.where(ARContent.company_id == company_filter)
    active_content = await db.execute(active_content_stmt)
    active_content_count = active_content.scalar() or 0

    active_companies_stmt = select(func.count()).select_from(Company).where(Company.status == "active")
    if company_filter is not None:
        active_companies_stmt = active_companies_stmt.where(Company.id == company_filter)
    active_companies = await db.execute(active_companies_stmt)
    active_companies_count = active_companies.scalar() or 0

    active_projects_stmt = select(func.count()).select_from(Project).where(Project.status == "active")
    if company_filter is not None:
        active_projects_stmt = active_projects_stmt.where(Project.company_id == company_filter)
    active_projects = await db.execute(active_projects_stmt)
    active_projects_count = active_projects.scalar() or 0
    
    storage_used_gb = compute_storage_used_gb()
    revenue = 0.0
    uptime = compute_uptime()
    
    return {
        "total_views": total_views_count,
        "unique_sessions": unique_sessions_count,
        "active_content": active_content_count,
        "storage_used_gb": storage_used_gb,
        "active_companies": active_companies_count,
        "active_projects": active_projects_count,
        "revenue": revenue,
        "uptime": uptime,
    }


@router.get("/summary")
async def analytics_summary(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    return await analytics_overview(request=request, db=db, current_user=current_user)


@router.get("/companies/{company_id}")
async def analytics_company(
    company_id: int,
    request: Request,
    company: Company = Depends(require_company_access),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    since = _utcnow_naive() - timedelta(days=30)
    views = await db.execute(select(func.count()).select_from(ARViewSession).where(ARViewSession.company_id == company_id, ARViewSession.created_at >= since))
    return {"company_id": company_id, "views_30_days": views.scalar() or 0}


@router.get("/company/{company_id}")
async def analytics_company_alias(
    company_id: int,
    request: Request,
    company: Company = Depends(require_company_access),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    return await analytics_company(
        company_id=company_id,
        request=request,
        company=company,
        db=db,
        current_user=current_user,
    )


@router.get("/projects/{project_id}")
async def analytics_project(
    project_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    since = _utcnow_naive() - timedelta(days=30)
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    if not getattr(current_user, 'is_super_admin', False):
        if project.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this project")

    views = await db.execute(select(func.count()).select_from(ARViewSession).where(ARViewSession.project_id == project_id, ARViewSession.created_at >= since))
    return {"project_id": project_id, "views_30_days": views.scalar() or 0}


@router.get("/ar-content/{content_id}")
async def analytics_content(
    content_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    since = _utcnow_naive() - timedelta(days=30)
    ar_content = await db.get(ARContent, content_id)
    if not ar_content:
        raise HTTPException(status_code=404, detail="AR content not found")

    if not getattr(current_user, 'is_super_admin', False):
        if ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")

    views = await db.execute(select(func.count()).select_from(ARViewSession).where(ARViewSession.ar_content_id == content_id, ARViewSession.created_at >= since))
    return {"ar_content_id": content_id, "views_30_days": views.scalar() or 0}


@router.get("/content/{content_id}")
async def analytics_content_alias(
    content_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Backward-compatible alias for older admin/frontend clients."""
    return await analytics_content(content_id=content_id, request=request, db=db, current_user=current_user)


@router.post("/ar-session")
@rate_limit("120/minute")
async def track_ar_session(payload: dict, request: Request, db: AsyncSession = Depends(get_db)):
    """Legacy endpoint kept for compatibility.

    Public endpoint (called by the unauthenticated AR viewer) — protected by
    rate limiting and strict input validation rather than auth.

    IMPORTANT: ARViewSession uses UUID FK fields; do not write sentinel 0 values.
    """
    unique_id: str | None = _clean_str(payload.get("ar_content_unique_id") or payload.get("portrait_id"))
    session_id_raw: str | None = _clean_str(payload.get("session_id"))

    if not unique_id:
        raise HTTPException(status_code=400, detail="ar_content_unique_id is required")
    if not session_id_raw:
        raise HTTPException(status_code=400, detail="session_id is required")

    try:
        session_uuid = uuid.UUID(str(session_id_raw))
    except Exception:
        raise HTTPException(status_code=400, detail="session_id must be UUID")

    stmt = select(ARContent).where(ARContent.unique_id == unique_id)
    res = await db.execute(stmt)
    ac = res.scalar_one_or_none()
    if not ac:
        raise HTTPException(status_code=404, detail="AR content not found")

    s = ARViewSession(
        ar_content_id=ac.id,
        project_id=ac.project_id,
        company_id=ac.company_id,
        session_id=str(session_uuid),  # Store UUID as string for SQLite compatibility
        user_agent=_clean_str(payload.get("user_agent"), _MAX_USER_AGENT),
        device_type=_clean_str(payload.get("device_type"), 32),
        device_model=_clean_str(payload.get("device_model"), 128),
        browser=_clean_str(payload.get("browser"), 128),
        os=_clean_str(payload.get("os"), 128),
        duration_seconds=_clean_duration(payload.get("duration_seconds")),
        tracking_quality=_clean_str(payload.get("tracking_quality"), 32),
        video_played=bool(payload.get("video_played")),
    )
    db.add(s)
    await db.commit()
    return {"status": "tracked", "session_id": str(session_uuid)}


@router.post("/mobile/sessions")
@rate_limit("120/minute")
async def mobile_session_start(payload: dict, request: Request, db: AsyncSession = Depends(get_db)):
    """Create AR mobile/browser session (minimal REST).

    Public endpoint (called by the unauthenticated AR viewer) — rate limited and
    validated, never trusting client-supplied IP/geo fields.
    """
    unique_id: str | None = _clean_str(payload.get("ar_content_unique_id"))
    session_id_raw: str | None = _clean_str(payload.get("session_id"))

    if not unique_id:
        raise HTTPException(status_code=400, detail="ar_content_unique_id is required")
    if not session_id_raw:
        raise HTTPException(status_code=400, detail="session_id is required")

    try:
        session_uuid = uuid.UUID(str(session_id_raw))
    except Exception:
        raise HTTPException(status_code=400, detail="session_id must be UUID")

    res = await db.execute(select(ARContent).where(ARContent.unique_id == unique_id))
    ac = res.scalar_one_or_none()
    if not ac:
        raise HTTPException(status_code=404, detail="AR content not found")

    # idempotency: do not create duplicates for same session_id
    existing = await db.execute(select(ARViewSession).where(ARViewSession.session_id == str(session_uuid)))
    if existing.scalar_one_or_none():
        return {"status": "exists", "session_id": str(session_uuid)}

    s = ARViewSession(
        ar_content_id=ac.id,
        project_id=ac.project_id,
        company_id=ac.company_id,
        session_id=str(session_uuid),  # Store UUID as string for SQLite compatibility
        user_agent=_clean_str(payload.get("user_agent"), _MAX_USER_AGENT),
        device_type=_clean_str(payload.get("device_type"), 32),
        device_model=_clean_str(payload.get("device_model"), 128),
        browser=_clean_str(payload.get("browser"), 128),
        os=_clean_str(payload.get("os"), 128),
        # Never trust a client-supplied IP; the server-derived value is authoritative.
        ip_address=None,
        duration_seconds=None,
        tracking_quality=_clean_str(payload.get("tracking_quality"), 32),
        video_played=bool(payload.get("video_played")),
    )
    db.add(s)
    await db.commit()
    return {"status": "created", "session_id": str(session_uuid)}


@router.post("/ar-diagnostic")
@rate_limit("240/minute")
async def ar_diagnostic_event(payload: dict, request: Request):
    """Приём диагностических событий AR (тайминги, этапы) при открытии viewer с ?diagnose=1.
    Логирует события для анализа зависаний на мобильных (MindAR start, _startVideo, _startAR и т.д.).

    Public endpoint — rate limited; all logged fields are bounded to prevent
    log-flooding / log-injection via unbounded payloads.
    """
    logger = structlog.get_logger()
    stage = _clean_str(payload.get("event") or payload.get("stage"), 64)
    duration_ms = _clean_duration(payload.get("duration_ms"))
    user_agent = _clean_str(payload.get("user_agent"), 200) or ""
    ar_content_unique_id = _clean_str(payload.get("ar_content_unique_id"), 128) or ""
    err = _clean_str(payload.get("error"), 500)
    logger.info(
        "ar_diagnostic",
        stage=stage,
        duration_ms=duration_ms,
        user_agent=user_agent or None,
        ar_content_unique_id=ar_content_unique_id or None,
        error=err,
    )
    return {"status": "ok"}


@router.post("/mobile/analytics")
@rate_limit("120/minute")
async def mobile_analytics_update(payload: dict, request: Request, db: AsyncSession = Depends(get_db)):
    """Update session analytics (minimal REST).

    Public endpoint (called by the unauthenticated AR viewer) — rate limited and
    strictly validated.
    """
    session_id_raw: str | None = _clean_str(payload.get("session_id"))
    if not session_id_raw:
        raise HTTPException(status_code=400, detail="session_id is required")

    try:
        session_uuid = uuid.UUID(str(session_id_raw))
    except Exception:
        raise HTTPException(status_code=400, detail="session_id must be UUID")

    res = await db.execute(select(ARViewSession).where(ARViewSession.session_id == str(session_uuid)))
    s = res.scalar_one_or_none()
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")

    if "duration_seconds" in payload:
        s.duration_seconds = _clean_duration(payload.get("duration_seconds"))
    if "tracking_quality" in payload:
        s.tracking_quality = _clean_str(payload.get("tracking_quality"), 32)
    if "video_played" in payload:
        s.video_played = bool(payload.get("video_played"))

    await db.commit()
    return {"status": "updated", "session_id": str(session_uuid)}


# Stages that the current and future V-Portal can report. They are deliberately
# distinct: a manifest request is not a marker recognition, and neither is a
# video playback.
_ALLOWED_EVENT_TYPES = frozenset({
    "qr_open", "manifest_request", "marker_detected", "video_played", "view_end",
    # V-Portal 1.1.0 client lifecycle. All are optional for old clients.
    "app_open", "qr_scan_success", "content_download_started",
    "content_download_completed", "content_download_failed",
    "offline_playback_started", "marker_tracking_lost", "marker_tracking_recovered",
    "video_playback_failed", "floating_mode_entered", "floating_audio_enabled",
    "recording_completed",
})


@router.post("/mobile/events")
@rate_limit("240/minute")
async def mobile_analytics_event(payload: dict, request: Request, db: AsyncSession = Depends(get_db)):
    """Record one discrete AR analytics event for a session.

    Public endpoint (the AR viewer is unauthenticated), rate limited and strictly
    validated. Events never create view sessions, so API calls cannot inflate
    the unique-visitor count. Signature checking is opt-in for the future
    V-Portal release and does not affect current clients.
    """
    if getattr(settings, "ANALYTICS_REQUIRE_SIGNED_EVENTS", False):
        raw = await request.body()
        supplied = request.headers.get("X-ARV-Event-Signature") or ""
        expected = hmac.new(
            settings.SECRET_KEY.encode("utf-8"), raw, hashlib.sha256
        ).hexdigest()
        if not supplied or not hmac.compare_digest(supplied, expected):
            raise HTTPException(status_code=401, detail="Invalid event signature")

    event_type = _clean_str(payload.get("event_type"), 40)
    if event_type not in _ALLOWED_EVENT_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported event_type")

    event_id = _clean_str(payload.get("event_id"), 64)
    if event_id:
        seen = (await db.execute(
            select(AnalyticsEvent.id).where(AnalyticsEvent.event_id == event_id)
        )).scalar_one_or_none()
        if seen is not None:
            return {"status": "duplicate", "event_type": event_type}

    session_uuid = None
    raw_session = _clean_str(payload.get("session_id"), 36)
    if raw_session:
        try:
            session_uuid = str(uuid.UUID(raw_session))
        except (ValueError, AttributeError, TypeError):
            raise HTTPException(status_code=400, detail="session_id must be UUID")

    unique_id = _clean_str(payload.get("ar_content_unique_id"), 128)
    ar_content = None
    if unique_id:
        res = await db.execute(select(ARContent).where(ARContent.unique_id == unique_id))
        ar_content = res.scalar_one_or_none()
    if ar_content is None and session_uuid:
        res = await db.execute(select(ARViewSession).where(ARViewSession.session_id == session_uuid))
        session = res.scalar_one_or_none()
        if session:
            res = await db.execute(select(ARContent).where(ARContent.id == session.ar_content_id))
            ar_content = res.scalar_one_or_none()
    if ar_content is None:
        raise HTTPException(status_code=404, detail="AR content not found")

    data = {
        key: value
        for key, value in payload.items()
        if key in {"source", "recognition_confidence", "duration_ms", "tracking_quality"}
        and isinstance(value, (str, int, float))
    }
    for key, value in list(data.items()):
        if isinstance(value, str):
            data[key] = value[:64]
        else:
            data[key] = float(value) if -1e9 <= value <= 1e9 else None

    db.add(AnalyticsEvent(
        ar_content_id=ar_content.id,
        project_id=ar_content.project_id,
        company_id=ar_content.company_id,
        session_id=session_uuid,
        event_id=event_id,
        event_type=event_type,
        data=data,
    ))
    if session_uuid and event_type == "video_played":
        res = await db.execute(select(ARViewSession).where(ARViewSession.session_id == session_uuid))
        session = res.scalar_one_or_none()
        if session:
            session.video_played = True
    await db.commit()
    return {"status": "recorded", "event_type": event_type, "session_id": session_uuid}


# ── Device compatibility diagnostics (pre-QR, privacy preserving) ────────

_ALLOWED_DIAGNOSTIC_EVENTS = frozenset({
    "app_open", "arcore_check", "arcore_session_created", "arcore_session_failed",
})


class DeviceDiagnosticPayload(BaseModel):
    """Bounded payload; forbidden device identifiers are not part of the schema."""

    event_id: str = Field(min_length=8, max_length=64)
    installation_id: str = Field(min_length=8, max_length=64)
    event_type: str = Field(default="arcore_check", max_length=40)
    app_version: str | None = Field(default=None, max_length=32)
    version_code: int | None = Field(default=None, ge=0, le=10_000_000)
    api_level: int | None = Field(default=None, ge=0, le=100)
    android_version: str | None = Field(default=None, max_length=32)
    manufacturer: str | None = Field(default=None, max_length=64)
    device_model: str | None = Field(default=None, max_length=96)
    arcore_version: str | None = Field(default=None, max_length=32)
    arcore_check: str | None = Field(default=None, max_length=48)
    arcore_session_result: str | None = Field(default=None, max_length=48)

    @field_validator("event_type")
    @classmethod
    def known_event(cls, value: str) -> str:
        if value not in _ALLOWED_DIAGNOSTIC_EVENTS:
            raise ValueError("unsupported event_type")
        return value

    @field_validator("arcore_check", "arcore_session_result")
    @classmethod
    def known_state(cls, value: str | None) -> str | None:
        if value is None:
            return None
        allowed = {
            "SUPPORTED_INSTALLED", "SUPPORTED_NOT_INSTALLED", "SUPPORTED_APK_TOO_OLD",
            "UNSUPPORTED_DEVICE_NOT_CAPABLE", "UNKNOWN_CHECKING", "UNKNOWN_TIMED_OUT",
            "UNKNOWN_ERROR", "SUCCESS", "FAILED",
        }
        if value not in allowed:
            raise ValueError("unsupported diagnostic state")
        return value


@router.post("/mobile/device-diagnostics")
@rate_limit("60/minute")
async def record_device_diagnostic(
    payload: DeviceDiagnosticPayload,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict:
    del request  # rate limiter requires the argument
    """Record one bounded device-compatibility event.

    No AR object/session is required. Identical event_ids are idempotent, so a
    retry after a network failure never double-counts a check.
    """
    existing = (await db.execute(
        select(DeviceDiagnostic.id).where(DeviceDiagnostic.event_id == payload.event_id)
    )).scalar_one_or_none()
    if existing is not None:
        return {"status": "duplicate", "event_id": payload.event_id}

    db.add(DeviceDiagnostic(**payload.model_dump()))
    await db.commit()
    return {"status": "recorded", "event_id": payload.event_id}
