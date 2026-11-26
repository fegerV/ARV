"""JSON endpoints tailored for the Vue administration application.

The existing resource APIs stay authoritative.  This module only provides
cross-resource aggregates and settings operations that were previously coupled
to Jinja rendering.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import case, desc, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps_authz import permissions_for_user, require_admin_v2_access, require_super_admin
from app.api.routes.auth import get_current_active_user
from app.core.database import get_db
from app.html.i18n import get_request_locale, normalize_locale
from app.models.ar_content import ARContent
from app.models.ar_view_session import ARViewSession
from app.models.backup import BackupHistory
from app.models.company import Company
from app.models.project import Project
from app.models.user import User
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
        "recent_content": [dict(row) for row in recent],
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
            }
            for row in content
        ],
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
        top_content = [dict(row) for row in (await db.execute(fallback_stmt)).mappings().all()]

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
