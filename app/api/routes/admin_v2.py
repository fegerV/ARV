"""JSON endpoints tailored for the Vue administration application.

The existing resource APIs stay authoritative.  This module only provides
cross-resource aggregates and settings operations that were previously coupled
to Jinja rendering.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import case, desc, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps_authz import permissions_for_user, require_admin_v2_access, require_super_admin
from app.api.routes.auth import get_current_active_user
from app.core.database import get_db
from app.html.i18n import get_request_locale, normalize_locale
from app.models.ar_content import ARContent
from app.models.ar_view_session import ARViewSession
from app.models.backup import BackupHistory
from app.models.device_diagnostic import DeviceDiagnostic
from app.models.company import Company
from app.models.project import Project
from app.models.user import User
from app.models.video import Video
from app.models.video_schedule import VideoSchedule
from app.models.video_rotation_schedule import VideoRotationSchedule
from app.schemas.settings import (
    APISettings,
    ARSettings,
    BackupSettings,
    GeneralSettings,
    IntegrationSettings,
    NotificationSettings,
    SecuritySettings,
    StorageSettings,
)
from app.services.settings_service import SettingsService
from app.services.video_scheduler import get_active_video, playback_explanations
from app.utils.signed_urls import sign_media_fields, sign_media_url

router = APIRouter(dependencies=[Depends(require_admin_v2_access)])


def _is_super_admin(user: User) -> bool:
    return bool(getattr(user, "is_super_admin", False))


def _tenant_condition(user: User, model):
    if _is_super_admin(user):
        return None
    company_id = getattr(user, "company_id", None)
    if company_id is None:
        return false()
    return model.company_id == company_id


def _day_bucket(db: AsyncSession):
    """Return a dialect-appropriate "truncate to day" expression for view sessions."""
    dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
    if dialect == "postgresql":
        return func.date_trunc("day", ARViewSession.created_at)
    return func.date(ARViewSession.created_at)


def _day_key(value) -> str:
    """Normalise a grouped day value (date, datetime or string) to ``YYYY-MM-DD``."""
    if hasattr(value, "date"):
        return value.date().isoformat()
    return str(value)[:10]


def _company_scope(user: User):
    """Scope the ``companies`` table itself.

    ``_tenant_condition`` assumes a ``company_id`` column, which ``Company``
    does not have — its tenant key is the primary key.
    """
    if _is_super_admin(user):
        return None
    company_id = getattr(user, "company_id", None)
    return Company.id == company_id if company_id is not None else false()


#: Upper bound for dropdown payloads. The selector is not paginated, so this
#: trades completeness on absurdly large tenants for a bounded response.
MAX_OPTIONS = 500


@router.get("/bootstrap")
async def bootstrap(
    request: Request,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Return the small, non-sensitive payload required to start the SPA."""
    all_settings = await SettingsService(db).get_all_settings()
    permissions = sorted(permissions_for_user(current_user))
    is_global_admin = _is_super_admin(current_user)
    return {
        "user": {
            "id": current_user.id,
            "email": current_user.email,
            "full_name": current_user.full_name,
            "role": current_user.role,
            "company_id": current_user.company_id,
            "is_super_admin": _is_super_admin(current_user),
        },
        "site": {
            "title": all_settings.general.site_title,
            "locale": get_request_locale(request),
            "timezone": all_settings.general.timezone,
        },
        "permissions": permissions,
        "flags": {"admin_v2": True},
        "available_modules": [
            "dashboard",
            "companies",
            "projects",
            "content",
            "videos",
            "calendar",
            "analytics",
            "notifications",
            "storage",
            *(["backups", "logs", "settings"] if is_global_admin else []),
        ],
    }


@router.get("/dashboard")
async def dashboard(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Return dashboard aggregates using five bounded SQL queries.

    The legacy page performs one query for every number. Conditional aggregates
    keep the response stable as the number of dashboard cards grows.
    """
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    since_30 = now - timedelta(days=30)
    since_7 = now - timedelta(days=7)
    trend_days = 14
    since_trend = (now - timedelta(days=trend_days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)

    company_scope = _company_scope(current_user)

    company_stmt = select(
        func.count(Company.id).label("total"),
        func.sum(case((Company.status == "active", 1), else_=0)).label("active"),
    )
    if company_scope is not None:
        company_stmt = company_stmt.where(company_scope)

    project_stmt = select(
        func.count(Project.id).label("total"),
        func.sum(case((Project.status == "active", 1), else_=0)).label("active"),
    )
    project_scope = _tenant_condition(current_user, Project)
    if project_scope is not None:
        project_stmt = project_stmt.where(project_scope)

    content_stmt = select(
        func.count(ARContent.id).label("total"),
        func.sum(case((ARContent.status == "ready", 1), else_=0)).label("ready"),
        func.sum(case((ARContent.status == "failed", 1), else_=0)).label("failed"),
        func.sum(case((ARContent.marker_status == "low_quality", 1), else_=0)).label("low_quality"),
        func.coalesce(func.sum(ARContent.views_count), 0).label("views"),
    )
    content_scope = _tenant_condition(current_user, ARContent)
    if content_scope is not None:
        content_stmt = content_stmt.where(content_scope)

    session_stmt = select(
        func.sum(case((ARViewSession.created_at >= since_30, 1), else_=0)).label("views_30d"),
        func.sum(case((ARViewSession.created_at >= since_7, 1), else_=0)).label("views_7d"),
        func.count(func.distinct(ARViewSession.session_id)).label("unique_sessions"),
    ).where(ARViewSession.created_at >= since_30)
    session_scope = _tenant_condition(current_user, ARViewSession)
    if session_scope is not None:
        session_stmt = session_stmt.where(session_scope)

    recent_stmt = (
        select(
            ARContent.id,
            ARContent.order_number,
            ARContent.status,
            ARContent.marker_status,
            ARContent.views_count,
            ARContent.thumbnail_url,
            ARContent.photo_url,
            ARContent.created_at,
            Company.name.label("company_name"),
            Project.name.label("project_name"),
        )
        .join(Company, Company.id == ARContent.company_id)
        .join(Project, Project.id == ARContent.project_id)
        .order_by(desc(ARContent.created_at))
        .limit(8)
    )
    if content_scope is not None:
        recent_stmt = recent_stmt.where(content_scope)

    day_expr = _day_bucket(db)
    trend_stmt = (
        select(day_expr.label("day"), func.count(ARViewSession.id).label("views"))
        .where(ARViewSession.created_at >= since_trend)
        .group_by(day_expr)
        .order_by(day_expr)
    )
    if content_scope is not None:
        trend_stmt = trend_stmt.where(content_scope)

    companies = (await db.execute(company_stmt)).one()
    projects = (await db.execute(project_stmt)).one()
    content = (await db.execute(content_stmt)).one()
    sessions = (await db.execute(session_stmt)).one()
    recent = (await db.execute(recent_stmt)).mappings().all()
    trend_rows = (await db.execute(trend_stmt)).all()

    trend_by_day = {_day_key(row.day): row.views or 0 for row in trend_rows}
    trend = []
    for offset in range(trend_days - 1, -1, -1):
        day = (now - timedelta(days=offset)).date()
        trend.append({"day": day.isoformat(), "views": trend_by_day.get(day.isoformat(), 0)})

    backup = None
    if _is_super_admin(current_user):
        last_backup = (
            await db.execute(
                select(
                    BackupHistory.id,
                    BackupHistory.status,
                    BackupHistory.started_at,
                    BackupHistory.finished_at,
                    BackupHistory.size_bytes,
                    BackupHistory.backup_type,
                    BackupHistory.verification_status,
                    BackupHistory.restore_test_status,
                )
                .order_by(desc(BackupHistory.started_at))
                .limit(1)
            )
        ).mappings().first()
        if last_backup is not None:
            backup = dict(last_backup)
            for key in ("started_at", "finished_at"):
                if backup.get(key) is not None:
                    backup[key] = backup[key].isoformat()
            backup["age_hours"] = (
                round((now - last_backup["started_at"]).total_seconds() / 3600, 1)
                if last_backup["started_at"]
                else None
            )

    return {
        "generated_at": now.isoformat(),
        "companies": {"total": companies.total or 0, "active": companies.active or 0},
        "projects": {"total": projects.total or 0, "active": projects.active or 0},
        "content": {
            "total": content.total or 0,
            "ready": content.ready or 0,
            "failed": content.failed or 0,
            "low_quality": content.low_quality or 0,
        },
        "views": {
            "total": content.views or 0,
            "last_30_days": sessions.views_30d or 0,
            "last_7_days": sessions.views_7d or 0,
            "unique_sessions_30d": sessions.unique_sessions or 0,
            "trend": trend,
        },
        "backup": backup,
        "recent_content": [
            sign_media_fields(dict(row), ("thumbnail_url", "photo_url"))
            for row in recent
        ],
    }


@router.get("/ar-content/{content_id}/rotation")
async def ar_content_rotation(
    content_id: int,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Expose the rotation schedule to the Vue detail page.

    The legacy Jinja page read this model directly. The write endpoints exist
    under ``/api/rotation`` but there was no authenticated read endpoint, so
    the new UI could not show or edit the current configuration.
    """
    scope = _tenant_condition(current_user, ARContent)
    stmt = select(ARContent.id).where(ARContent.id == content_id)
    if scope is not None:
        stmt = stmt.where(scope)
    visible = (await db.execute(stmt)).scalar_one_or_none()
    if visible is None:
        raise HTTPException(status_code=404, detail="AR content not found")

    schedule = (
        await db.execute(
            select(VideoRotationSchedule).where(
                VideoRotationSchedule.ar_content_id == content_id
            )
        )
    ).scalar_one_or_none()

    if schedule is None:
        return {"content_id": content_id, "schedule": None}

    def iso(value):
        return value.isoformat() if value is not None else None

    return {
        "content_id": content_id,
        "schedule": {
            "id": schedule.id,
            "rotation_type": schedule.rotation_type,
            "default_video_id": schedule.default_video_id,
            "date_rules": schedule.date_rules or [],
            "video_sequence": schedule.video_sequence or [],
            "current_index": schedule.current_index or 0,
            "random_seed": schedule.random_seed,
            "no_repeat_days": schedule.no_repeat_days or 1,
            "cron_expression": schedule.cron_expression,
            "time_of_day": iso(schedule.time_of_day),
            "day_of_week": schedule.day_of_week,
            "day_of_month": schedule.day_of_month,
            "is_active": bool(schedule.is_active),
            "next_change_at": iso(schedule.next_change_at),
            "last_changed_at": iso(schedule.last_changed_at),
            "notify_before_expiry_days": schedule.notify_before_expiry_days or 7,
        },
    }


@router.get("/options/companies")
async def company_options(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Return the company selector payload for forms and filters.

    The paginated ``/api/companies`` endpoint only accepts a page size of 20-50,
    which silently truncated dropdowns on larger installations.
    """
    stmt = select(Company.id, Company.name, Company.status).order_by(Company.name).limit(MAX_OPTIONS)
    scope = _company_scope(current_user)
    if scope is not None:
        stmt = stmt.where(scope)
    rows = (await db.execute(stmt)).all()
    return {
        "items": [
            {"id": row[0], "name": row[1], "label": row[1], "status": row[2]}
            for row in rows
        ]
    }


@router.get("/options/projects")
async def project_options(
    company_id: int | None = Query(default=None, ge=1),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Return the project selector payload, optionally narrowed to one company."""
    stmt = (
        select(Project.id, Project.name, Project.company_id, Project.status)
        .order_by(Project.name)
        .limit(MAX_OPTIONS)
    )
    scope = _tenant_condition(current_user, Project)
    if scope is not None:
        stmt = stmt.where(scope)
    if company_id is not None:
        # A foreign company_id simply matches no rows for a tenant user; the
        # tenant scope above already fails closed.
        stmt = stmt.where(Project.company_id == company_id)
    rows = (await db.execute(stmt)).all()
    return {
        "items": [
            {
                "id": row[0],
                "name": row[1],
                "label": row[1],
                "company_id": row[2],
                "status": row[3],
            }
            for row in rows
        ]
    }


@router.get("/search")
async def global_search(
    q: str = Query(..., min_length=2, max_length=80),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Search companies, projects and AR content for the command palette.

    Every group is bounded and tenant-scoped, so the palette can be queried on
    each keystroke without loading a list page.
    """
    term_value = q.strip()
    if len(term_value) < 2:
        return {"query": term_value, "companies": [], "projects": [], "content": []}
    term = f"%{term_value}%"

    company_stmt = (
        select(Company.id, Company.name, Company.status)
        .where(Company.name.ilike(term))
        .order_by(Company.name)
        .limit(5)
    )
    company_scope = _company_scope(current_user)
    if company_scope is not None:
        company_stmt = company_stmt.where(company_scope)

    project_stmt = (
        select(Project.id, Project.name, Project.company_id)
        .where(Project.name.ilike(term))
        .order_by(Project.name)
        .limit(5)
    )
    project_scope = _tenant_condition(current_user, Project)
    if project_scope is not None:
        project_stmt = project_stmt.where(project_scope)

    content_stmt = (
        select(
            ARContent.id,
            ARContent.order_number,
            ARContent.customer_name,
            ARContent.customer_phone,
            ARContent.customer_email,
            ARContent.status,
            ARContent.marker_status,
            ARContent.thumbnail_url,
            ARContent.photo_url,
            ARContent.created_at,
        )
        .where(
            or_(
                ARContent.order_number.ilike(term),
                ARContent.customer_name.ilike(term),
                ARContent.customer_phone.ilike(term),
                ARContent.customer_email.ilike(term),
            )
        )
        .order_by(desc(ARContent.created_at))
        .limit(8)
    )
    content_scope = _tenant_condition(current_user, ARContent)
    if content_scope is not None:
        content_stmt = content_stmt.where(content_scope)

    companies = (await db.execute(company_stmt)).all()
    projects = (await db.execute(project_stmt)).all()
    content = (await db.execute(content_stmt)).mappings().all()

    return {
        "query": term_value,
        "companies": [{"id": row.id, "name": row.name, "status": row.status} for row in companies],
        "projects": [
            {"id": row.id, "name": row.name, "company_id": row.company_id} for row in projects
        ],
        "content": [
            sign_media_fields(
                {
                    "id": row["id"],
                    "order_number": row["order_number"],
                    "customer_name": row["customer_name"],
                    "customer_phone": row["customer_phone"],
                    "customer_email": row["customer_email"],
                    "status": row["status"],
                    "marker_status": row["marker_status"],
                    "thumbnail_url": row["thumbnail_url"],
                    "photo_url": row["photo_url"],
                },
                ("thumbnail_url", "photo_url"),
            )
            for row in content
        ],
    }


@router.get("/videos")
async def list_videos(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: str | None = Query(None, max_length=120),
    status: str | None = Query(None, max_length=50),
    content_id: int | None = Query(None, ge=1),
    in_use: bool | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> dict:
    """Cross-content video library with usage counts for the Vue admin."""
    company_condition = _tenant_condition(current_user, ARContent)
    join = Video.ar_content_id == ARContent.id

    filters = []
    if search:
        term = f"%{search.strip()}%"
        filters.append(or_(
            Video.filename.ilike(term),
            ARContent.order_number.ilike(term),
            ARContent.customer_name.ilike(term),
        ))
    if status:
        filters.append(Video.status == status)
    if content_id is not None:
        filters.append(Video.ar_content_id == content_id)
    if in_use is True:
        used_ids: set[int] = set()
        visible_stmt = select(ARContent.id)
        if company_condition is not None:
            visible_stmt = visible_stmt.where(company_condition)
        visible_ids = list((await db.execute(visible_stmt)).scalars().all())
        if visible_ids:
            rules = (await db.execute(
                select(VideoRotationSchedule).where(
                    VideoRotationSchedule.ar_content_id.in_(visible_ids)
                )
            )).scalars().all()
            for rule in rules:
                if not rule.is_active:
                    continue
                if rule.default_video_id:
                    used_ids.add(int(rule.default_video_id))
                for entry in rule.video_sequence or []:
                    try:
                        used_ids.add(int(entry))
                    except (TypeError, ValueError):
                        continue
                for entry in rule.date_rules or []:
                    try:
                        used_ids.add(int(entry.get("video_id")))
                    except (TypeError, ValueError, AttributeError):
                        continue
        filters.append(or_(
            Video.is_active.is_(True),
            Video.id.in_(used_ids),
            select(VideoSchedule.id).where(VideoSchedule.video_id == Video.id).exists(),
        ))

    count_stmt = select(func.count(Video.id)).join(ARContent, join)
    if company_condition is not None:
        count_stmt = count_stmt.where(company_condition)
    if filters:
        count_stmt = count_stmt.where(*filters)
    total = (await db.execute(count_stmt)).scalar_one()

    stmt = (
        select(Video)
        .join(ARContent, join)
        .options(selectinload(Video.ar_content), selectinload(Video.schedules))
        .order_by(Video.created_at.desc(), Video.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    if company_condition is not None:
        stmt = stmt.where(company_condition)
    if filters:
        stmt = stmt.where(*filters)
    videos = (await db.execute(stmt)).scalars().all()

    content_ids = [video.ar_content_id for video in videos]
    rotations: list[VideoRotationSchedule] = []
    if content_ids:
        rotations = (await db.execute(
            select(VideoRotationSchedule)
            .where(VideoRotationSchedule.ar_content_id.in_(content_ids))
        )).scalars().all()

    def rotation_usage(video: Video) -> int:
        count = 0
        for schedule in rotations:
            if not schedule.is_active or schedule.ar_content_id != video.ar_content_id:
                continue
            if schedule.default_video_id == video.id:
                count += 1
            for entry in schedule.video_sequence or []:
                try:
                    if int(entry) == video.id:
                        count += 1
                        break
                except (TypeError, ValueError):
                    continue
            for entry in schedule.date_rules or []:
                try:
                    if int(entry.get("video_id")) == video.id:
                        count += 1
                        break
                except (TypeError, ValueError, AttributeError):
                    continue
        return count

    items = []
    for video in videos:
        content = video.ar_content
        schedule_count = len([s for s in (video.schedules or []) if s.status == "active"])
        rotation_count = rotation_usage(video)
        items.append({
            "id": video.id,
            "ar_content_id": video.ar_content_id,
            "order_number": content.order_number if content else None,
            "customer_name": content.customer_name if content else None,
            "company_id": content.company_id if content else None,
            "filename": video.filename,
            "preview_url": sign_media_url(video.preview_url),
            "video_url": sign_media_url(video.video_url),
            "duration": video.duration,
            "width": video.width,
            "height": video.height,
            "size_bytes": video.size_bytes,
            "mime_type": video.mime_type,
            "status": video.status,
            "is_active": bool(video.is_active),
            "rotation_type": video.rotation_type,
            "subscription_end": video.subscription_end,
            "schedules_count": schedule_count,
            "rotation_count": rotation_count,
            "in_use": bool(schedule_count or rotation_count or video.is_active),
        })

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size,
    }


class PlaybackSimulationRequest(BaseModel):
    at: datetime = Field(..., description="Instant to evaluate; naive values are interpreted in `timezone`")
    timezone: str | None = Field(None, max_length=64)


def _admin_timezone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Unknown or invalid timezone")


def _utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@router.post("/ar-content/{content_id}/playback-simulate")
async def simulate_playback(
    content_id: int,
    payload: PlaybackSimulationRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Dry-run playback at an arbitrary instant without changing any state.

    Uses the same server-side resolver as the public viewer manifest, so the
    simulator cannot disagree with what the app will actually play.
    """
    tz = _admin_timezone(payload.timezone)
    scope = _tenant_condition(current_user, ARContent)
    visible_stmt = select(ARContent.id).where(ARContent.id == content_id)
    if scope is not None:
        visible_stmt = visible_stmt.where(scope)
    if (await db.execute(visible_stmt)).scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="AR content not found")

    at = payload.at.replace(tzinfo=tz) if payload.at.tzinfo is None else payload.at
    at_utc = at.astimezone(timezone.utc)
    result = await get_active_video(content_id, db, at=at_utc, timezone_name=str(tz))
    video = result["video"] if result else None

    return {
        "at": _utc_iso(at_utc),
        "local_date": at.astimezone(tz).date().isoformat(),
        "timezone": str(tz),
        "content_id": content_id,
        "video_id": video.id if video else None,
        "filename": video.filename if video else None,
        "source": result["source"] if result else None,
        "schedule_id": result["schedule_id"] if result else None,
        "expires_in": result["expires_in"] if result else None,
        "explanations": playback_explanations(result, at.astimezone(tz).date()),
        "mutated": False,
    }


@router.get("/calendar/events")
async def calendar_events(
    from_: date = Query(..., alias="from"),
    to: date = Query(...),
    content_id: int | None = Query(None, ge=1),
    project_id: int | None = Query(None, ge=1),
    tz_name: str = Query("UTC", alias="timezone", max_length=64),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Global scheduled-story calendar, resolved by the playback engine."""
    tz = _admin_timezone(tz_name)
    if to < from_:
        raise HTTPException(status_code=400, detail="`to` must not be before `from`")
    if (to - from_).days > 62:
        raise HTTPException(status_code=400, detail="Date range must not exceed 63 days")

    scope = _tenant_condition(current_user, ARContent)
    stmt = select(ARContent).order_by(ARContent.order_number.asc())
    if scope is not None:
        stmt = stmt.where(scope)
    if content_id is not None:
        stmt = stmt.where(ARContent.id == content_id)
    if project_id is not None:
        stmt = stmt.where(ARContent.project_id == project_id)
    contents = list((await db.execute(stmt.limit(50))).scalars().all())

    events: list[dict] = []
    for content in contents:
        windows_stmt = (
            select(VideoSchedule)
            .join(Video, VideoSchedule.video_id == Video.id)
            .where(
                Video.ar_content_id == content.id,
                VideoSchedule.status == "active",
                VideoSchedule.start_time.isnot(None),
                VideoSchedule.end_time.isnot(None),
            )
        )
        windows = list((await db.execute(windows_stmt)).scalars().all())
        overlaps = [
            left for left in windows
            for right in windows
            if left.id < right.id
            and left.video_id != right.video_id
            and left.start_time < right.end_time
            and right.start_time < left.end_time
        ]

        day = from_
        while day <= to:
            at_local = datetime.combine(day, time(12, 0), tzinfo=tz)
            result = await get_active_video(
                content.id, db, at=at_local.astimezone(timezone.utc), timezone_name=str(tz)
            )
            video = result["video"] if result else None
            warnings: list[str] = []
            if overlaps:
                warnings.append("cross-video schedule windows overlap for this object")
            if result and result.get("expires_in") is not None and result["expires_in"] <= 7:
                warnings.append(f"video subscription expires in {result['expires_in']} days")
            events.append({
                "date": day.isoformat(),
                "content_id": content.id,
                "order_number": content.order_number,
                "project_id": content.project_id,
                "company_id": content.company_id,
                "video_id": video.id if video else None,
                "filename": video.filename if video else None,
                "source": result["source"] if result else None,
                "warnings": warnings,
            })
            day += timedelta(days=1)

    return {
        "from": from_.isoformat(),
        "to": to.isoformat(),
        "timezone": str(tz),
        "events": events,
    }


@router.get("/analytics/device-compatibility")
async def device_compatibility(
    days: int = Query(30, ge=1, le=365),
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
    app_version: str | None = None,
    android_version: str | None = None,
    device_model: str | None = None,
) -> dict:
    """Global diagnostics: latest check per installation, aggregated in SQL."""
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    filters = [DeviceDiagnostic.created_at >= since]
    for column, value in ((DeviceDiagnostic.app_version, app_version),
                          (DeviceDiagnostic.android_version, android_version),
                          (DeviceDiagnostic.device_model, device_model)):
        if value is not None:
            filters.append(column == value)
    ranked = select(
        DeviceDiagnostic.installation_id, DeviceDiagnostic.arcore_check,
        func.row_number().over(partition_by=DeviceDiagnostic.installation_id,
                               order_by=(DeviceDiagnostic.created_at.desc(), DeviceDiagnostic.id.desc())).label("position"),
    ).where(*filters, DeviceDiagnostic.event_type == "arcore_check").subquery()
    latest = select(ranked.c.arcore_check, func.count()).where(ranked.c.position == 1).group_by(ranked.c.arcore_check)
    counts = dict((await db.execute(latest)).all())
    states = ("SUPPORTED_INSTALLED", "SUPPORTED_NOT_INSTALLED", "SUPPORTED_APK_TOO_OLD",
              "UNSUPPORTED_DEVICE_NOT_CAPABLE", "UNKNOWN_CHECKING", "UNKNOWN_TIMED_OUT", "UNKNOWN_ERROR")
    by_state = {state: counts.get(state, 0) for state in states}
    by_state["UNKNOWN_ERROR"] += sum(count for state, count in counts.items() if state not in states)
    supported = sum(by_state[state] for state in states if state.startswith("SUPPORTED"))
    known = supported + by_state["UNSUPPORTED_DEVICE_NOT_CAPABLE"]
    events, installations = (await db.execute(select(
        func.count(DeviceDiagnostic.id), func.count(func.distinct(DeviceDiagnostic.installation_id)),
    ).where(*filters))).one()

    async def groups(column, label):
        rows = (await db.execute(select(column, func.count(func.distinct(DeviceDiagnostic.installation_id)).label("n"))
            .where(*filters, column.is_not(None)).group_by(column).order_by(desc("n"), column).limit(10))).all()
        return [{label: value, "installations": count} for value, count in rows]

    history = dict((await db.execute(select(DeviceDiagnostic.arcore_check, func.count())
        .where(*filters, DeviceDiagnostic.event_type == "arcore_check").group_by(DeviceDiagnostic.arcore_check))).all())
    sessions = dict((await db.execute(select(DeviceDiagnostic.arcore_session_result,
        func.count(func.distinct(DeviceDiagnostic.installation_id))).where(*filters)
        .group_by(DeviceDiagnostic.arcore_session_result))).all())
    return {
        "days": days, "events_total": events, "installations_total": installations,
        "checked_installations": sum(by_state.values()), "supported_installations": supported,
        "support_denominator": known, "unknown_installations": sum(by_state.values()) - known,
        "supported_percent": round(100.0 * supported / known, 1) if known else 0.0,
        "by_state": by_state, "historical_check_events": {str(k): v for k, v in history.items()},
        "top_models": await groups(DeviceDiagnostic.device_model, "model"),
        "android_versions": await groups(DeviceDiagnostic.android_version, "version"),
        "app_versions": await groups(DeviceDiagnostic.app_version, "version"),
        "session_results": {state: sessions.get(state, 0) for state in ("SUCCESS", "FAILED")},
    }


@router.get("/settings")
async def read_settings(
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Return settings without returning stored credentials to the browser."""
    del current_user
    data = (await SettingsService(db).get_all_settings()).model_dump(mode="json")
    notifications = data["notifications"]
    notifications["has_smtp_password"] = bool(notifications.get("smtp_password"))
    notifications["has_telegram_bot_token"] = bool(notifications.get("telegram_bot_token"))
    notifications["smtp_password"] = None
    notifications["telegram_bot_token"] = None
    return data


@router.get("/analytics")
async def analytics(
    days: int = Query(30, ge=7, le=365),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Return the analytics workspace in bounded, tenant-scoped queries."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    # ``daily`` contains exactly ``days`` calendar dates ending today. Align the
    # SQL window with that range so summary cards and the chart cover the same
    # data (a rolling 24h window would include one extra calendar date).
    since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    scope = _tenant_condition(current_user, ARViewSession)

    def scoped(stmt):
        return stmt.where(scope) if scope is not None else stmt

    summary = (
        await db.execute(
            scoped(
                select(
                    func.count(ARViewSession.id).label("views"),
                    func.count(func.distinct(ARViewSession.session_id)).label("unique_sessions"),
                    func.coalesce(func.avg(ARViewSession.duration_seconds), 0).label("avg_duration"),
                    func.sum(case((ARViewSession.video_played.is_(True), 1), else_=0)).label("video_plays"),
                ).where(ARViewSession.created_at >= since)
            )
        )
    ).one()

    day_expr = _day_bucket(db)
    daily_rows = (
        await db.execute(
            scoped(
                select(day_expr.label("day"), func.count(ARViewSession.id).label("views"))
                .where(ARViewSession.created_at >= since)
                .group_by(day_expr)
                .order_by(day_expr)
            )
        )
    ).mappings().all()
    device_rows = (
        await db.execute(
            scoped(
                select(func.coalesce(ARViewSession.device_type, "Неизвестно").label("name"), func.count().label("value"))
                .where(ARViewSession.created_at >= since)
                .group_by(ARViewSession.device_type)
                .order_by(desc("value"))
                .limit(8)
            )
        )
    ).mappings().all()
    browser_rows = (
        await db.execute(
            scoped(
                select(func.coalesce(ARViewSession.browser, "Неизвестно").label("name"), func.count().label("value"))
                .where(ARViewSession.created_at >= since)
                .group_by(ARViewSession.browser)
                .order_by(desc("value"))
                .limit(8)
            )
        )
    ).mappings().all()
    model_rows = (
        await db.execute(
            scoped(
                select(
                    ARViewSession.device_model.label("name"),
                    ARViewSession.os.label("os"),
                    func.count().label("value"),
                )
                .where(
                    ARViewSession.created_at >= since,
                    ARViewSession.device_model.isnot(None),
                    ARViewSession.device_model != "",
                )
                .group_by(ARViewSession.device_model, ARViewSession.os)
                .order_by(desc("value"))
                .limit(8)
            )
        )
    ).mappings().all()
    company_rows = (
        await db.execute(
            scoped(
                select(
                    ARViewSession.company_id.label("id"),
                    func.count().label("views"),
                    func.count(func.distinct(ARViewSession.session_id)).label("sessions"),
                    func.coalesce(func.avg(ARViewSession.duration_seconds), 0).label("avg_duration"),
                    func.sum(case((ARViewSession.video_played.is_(True), 1), else_=0)).label("video_plays"),
                )
                .where(ARViewSession.created_at >= since)
                .group_by(ARViewSession.company_id)
                .order_by(desc("views"))
                .limit(8)
            )
        )
    ).mappings().all()
    top_rows = (
        await db.execute(
            scoped(
                select(
                    ARContent.id,
                    ARContent.order_number,
                    ARContent.thumbnail_url,
                    ARContent.photo_url,
                    ARContent.company_id,
                    Company.name.label("company_name"),
                    func.count(ARViewSession.id).label("views"),
                )
                .join(ARViewSession, ARViewSession.ar_content_id == ARContent.id)
                .join(Company, ARContent.company_id == Company.id, isouter=True)
                .where(ARViewSession.created_at >= since)
                .group_by(
                    ARContent.id, ARContent.order_number, ARContent.thumbnail_url,
                    ARContent.photo_url, ARContent.company_id, Company.name,
                )
                .order_by(desc("views"))
                .limit(8)
            )
        )
    ).mappings().all()

    company_names: dict[int, str] = {}
    if company_rows:
        ids = [row["id"] for row in company_rows if row["id"] is not None]
        if ids:
            for row in (await db.execute(select(Company.id, Company.name).where(Company.id.in_(ids)))).all():
                company_names[row[0]] = row[1]

    top_content = [dict(row) for row in top_rows]
    if not top_content:
        fallback_scope = _tenant_condition(current_user, ARContent)
        fallback_stmt = (
            select(
                ARContent.id,
                ARContent.order_number,
                ARContent.thumbnail_url,
                ARContent.photo_url,
                ARContent.company_id,
                Company.name.label("company_name"),
                ARContent.views_count.label("views"),
            )
            .join(Company, ARContent.company_id == Company.id, isouter=True)
            .where(ARContent.views_count > 0)
            .order_by(desc(ARContent.views_count))
            .limit(8)
        )
        if fallback_scope is not None:
            fallback_stmt = fallback_stmt.where(fallback_scope)
        top_content = [
            sign_media_fields(dict(row), ("thumbnail_url", "photo_url"))
            for row in (await db.execute(fallback_stmt)).mappings().all()
        ]

    top_content = [
        sign_media_fields(item, ("thumbnail_url", "photo_url"))
        for item in top_content
    ]

    daily_map = {_day_key(row["day"]): row["views"] for row in daily_rows}
    daily = [
        {"day": (now.date() - timedelta(days=days - 1 - offset)).isoformat(),
         "views": daily_map.get((now.date() - timedelta(days=days - 1 - offset)).isoformat(), 0)}
        for offset in range(days)
    ]

    views = summary.views or 0
    return {
        "days": days,
        "generated_at": now.isoformat(),
        "summary": {
            "views": views,
            "unique_sessions": summary.unique_sessions or 0,
            "avg_duration": round(float(summary.avg_duration or 0), 1),
            "video_rate": round((summary.video_plays or 0) / views * 100, 1) if views else 0,
        },
        "daily": daily,
        "devices": [dict(row) for row in device_rows],
        "browsers": [dict(row) for row in browser_rows],
        "device_models": [
            {"name": f"{row['name']} ({row['os']})" if row["os"] else row["name"], "value": row["value"]}
            for row in model_rows
        ],
        "companies": [
            {
                "id": row["id"],
                "name": company_names.get(row["id"], f"Компания #{row['id']}"),
                "views": row["views"],
                "sessions": row["sessions"],
                "avg_duration": round(float(row["avg_duration"] or 0), 1),
                "video_rate": round((row["video_plays"] or 0) / row["views"] * 100, 1) if row["views"] else 0,
            }
            for row in company_rows
            if row["id"] is not None
        ],
        "top_content": top_content,
    }


SettingsSection = Literal[
    "general", "security", "storage", "notifications", "api", "integrations", "ar", "backup"
]

_SETTINGS_SCHEMAS = {
    "general": GeneralSettings,
    "security": SecuritySettings,
    "storage": StorageSettings,
    "notifications": NotificationSettings,
    "api": APISettings,
    "integrations": IntegrationSettings,
    "ar": ARSettings,
    "backup": BackupSettings,
}

_SETTINGS_METHODS = {
    "general": "update_general_settings",
    "security": "update_security_settings",
    "storage": "update_storage_settings",
    "notifications": "update_notification_settings",
    "api": "update_api_settings",
    "integrations": "update_integration_settings",
    "ar": "update_ar_settings",
    "backup": "update_backup_settings",
}


@router.put("/settings/{section}")
async def update_settings(
    section: SettingsSection,
    payload: dict,
    request: Request,
    current_user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Validate and update one settings section atomically."""
    del current_user
    service = SettingsService(db)
    current = await service.get_all_settings()
    current_section = getattr(current, section)

    # Secret inputs are write-only. Empty values mean "keep the existing one".
    if section == "notifications":
        for secret in ("smtp_password", "telegram_bot_token"):
            if not payload.get(secret):
                payload[secret] = getattr(current_section, secret)

    schema = _SETTINGS_SCHEMAS[section]
    validated = schema.model_validate(payload)

    if section == "backup":
        ladder = (
            validated.backup_keep_daily,
            validated.backup_keep_weekly,
            validated.backup_keep_monthly,
            validated.backup_keep_yearly,
        )
        if not any(value > 0 for value in ladder):
            raise HTTPException(status_code=422, detail="At least one backup retention level must be positive")

    updated = await getattr(service, _SETTINGS_METHODS[section])(validated)

    if section == "general":
        locale = normalize_locale(updated.language)
        request.session["language"] = locale
        request.state.locale = locale

    if section == "backup":
        from app.core.scheduler import reschedule_backup

        reschedule_backup(
            updated.backup_cron,
            enabled=updated.backup_enabled and bool(updated.backup_company_id),
        )

    result = updated.model_dump(mode="json")
    if section == "notifications":
        result["has_smtp_password"] = bool(result.get("smtp_password"))
        result["has_telegram_bot_token"] = bool(result.get("telegram_bot_token"))
        result["smtp_password"] = None
        result["telegram_bot_token"] = None
    return {"section": section, "settings": result}
