"""API routes for video rotation schedules.

Mounted at ``/api/rotation`` in ``main.py``.
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.api.deps_authz import require_permission, require_resource_access
from app.services.manifest_cache import invalidate_manifest
from app.api.routes.auth import get_current_active_user
from app.models.video import Video
from app.models.video_rotation_schedule import VideoRotationSchedule
from app.models.ar_content import ARContent

router = APIRouter()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Mass-assignment protection: only these columns may be written through the
# rotation endpoints. `id`, `ar_content_id` and timestamps are excluded so a
# caller cannot re-parent a schedule to another tenant's AR content.
_ROTATION_UPDATABLE_FIELDS = frozenset({
    "rotation_type",
    "default_video_id",
    "date_rules",
    "video_sequence",
    "current_index",
    "random_seed",
    "no_repeat_days",
    "cron_expression",
    "time_of_day",
    "day_of_week",
    "day_of_month",
    "is_active",
    "next_change_at",
    "last_changed_at",
    "notify_before_expiry_days",
})


def _sanitise_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Coerce types that arrive as strings from the frontend.

    Unknown keys (including ``id`` and ``ar_content_id``) are dropped.
    """
    clean: dict[str, Any] = {}
    try:
        return _coerce_payload(payload, clean)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid rotation payload")


def _coerce_payload(payload: dict[str, Any], clean: dict[str, Any]) -> dict[str, Any]:
    for key, value in payload.items():
        if key not in _ROTATION_UPDATABLE_FIELDS:
            continue
        if key == "default_video_id":
            if value is None or value == "" or value == "null":
                clean[key] = None
            else:
                clean[key] = int(value)
        elif key in ("no_repeat_days", "notify_before_expiry_days", "current_index",
                      "day_of_week", "day_of_month"):
            clean[key] = int(value) if value is not None else None
        elif key == "is_active":
            if isinstance(value, str):
                clean[key] = value.strip().lower() in ("1", "true", "yes", "on")
            else:
                clean[key] = bool(value)
        elif key == "video_sequence":
            if isinstance(value, list):
                clean[key] = [int(v) for v in value if v is not None]
            else:
                clean[key] = []
        else:
            clean[key] = value
    return clean


async def validate_video_ids(clean: dict[str, Any], content_id: int, db: AsyncSession) -> None:
    """Reject foreign or unknown video IDs before any rotation write."""
    ids: set[int] = set()
    default_id = clean.get("default_video_id")
    if default_id is not None:
        ids.add(int(default_id))
    for item in clean.get("video_sequence") or []:
        ids.add(int(item))
    for rule in clean.get("date_rules") or []:
        if isinstance(rule, dict) and rule.get("video_id") is not None:
            ids.add(int(rule["video_id"]))
    if not ids:
        return

    found = (await db.execute(
        select(Video.id).where(Video.id.in_(ids), Video.ar_content_id == content_id)
    )).scalars().all()
    if set(found) != ids:
        raise HTTPException(
            status_code=400,
            detail="Rotation video IDs must belong to this AR content",
        )


# ---------------------------------------------------------------------------
# POST  /api/rotation/ar-content/{content_id}   — create or update
# ---------------------------------------------------------------------------

@router.post("/ar-content/{content_id}")
async def set_rotation(
    content_id: int,
    payload: dict[str, Any],
    current_user=Depends(require_permission("schedule.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Create or update a rotation schedule for an AR content item."""
    ar_content = await db.get(ARContent, content_id)
    if not ar_content:
        raise HTTPException(status_code=404, detail="AR content not found")

    if not getattr(current_user, 'is_super_admin', False):
        if ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")

    clean = _sanitise_payload(payload)
    await validate_video_ids(clean, content_id, db)

    stmt = select(VideoRotationSchedule).where(
        VideoRotationSchedule.ar_content_id == content_id
    )
    result = await db.execute(stmt)
    existing = result.scalar_one_or_none()

    if existing:
        for k, v in clean.items():
            if hasattr(existing, k):
                setattr(existing, k, v)
        await db.commit()
        await invalidate_manifest(getattr(ar_content, "unique_id", None))
        await db.refresh(existing)
        return {"id": existing.id, "status": "updated"}

    sched = VideoRotationSchedule(
        ar_content_id=content_id,
        rotation_type=clean.get("rotation_type", "fixed"),
        default_video_id=clean.get("default_video_id"),
        date_rules=clean.get("date_rules", []),
        video_sequence=clean.get("video_sequence", []),
        current_index=clean.get("current_index", 0),
        random_seed=clean.get("random_seed"),
        no_repeat_days=clean.get("no_repeat_days", 1),
        time_of_day=clean.get("time_of_day"),
        day_of_week=clean.get("day_of_week"),
        day_of_month=clean.get("day_of_month"),
        cron_expression=clean.get("cron_expression"),
        is_active=clean.get("is_active", True),
        notify_before_expiry_days=clean.get("notify_before_expiry_days", 7),
    )
    db.add(sched)
    await db.flush()
    await db.commit()
    await invalidate_manifest(getattr(ar_content, "unique_id", None))
    await db.refresh(sched)
    return {"id": sched.id, "status": "created"}


# ---------------------------------------------------------------------------
# PUT  /api/rotation/{schedule_id}   — update existing
# ---------------------------------------------------------------------------

@router.put("/{schedule_id}")
async def update_rotation(
    schedule_id: int,
    payload: dict[str, Any],
    current_user=Depends(require_permission("schedule.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Update an existing rotation schedule by id."""
    sched = await db.get(VideoRotationSchedule, schedule_id)
    if not sched:
        raise HTTPException(status_code=404, detail="Rotation schedule not found")

    ar_content = await db.get(ARContent, sched.ar_content_id)
    if not getattr(current_user, 'is_super_admin', False):
        if ar_content and ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this rotation schedule")

    clean = _sanitise_payload(payload)
    await validate_video_ids(clean, sched.ar_content_id, db)
    for k, v in clean.items():
        if hasattr(sched, k):
            setattr(sched, k, v)

    await db.commit()
    await invalidate_manifest(getattr(ar_content, "unique_id", None) if ar_content else None)
    await db.refresh(sched)
    return {"status": "updated", "id": sched.id}


# ---------------------------------------------------------------------------
# DELETE  /api/rotation/{schedule_id}
# ---------------------------------------------------------------------------

@router.delete("/{schedule_id}")
async def delete_rotation(
    schedule_id: int,
    current_user=Depends(require_permission("schedule.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Delete a rotation schedule."""
    sched = await db.get(VideoRotationSchedule, schedule_id)
    if not sched:
        raise HTTPException(status_code=404, detail="Rotation schedule not found")

    ar_content = await db.get(ARContent, sched.ar_content_id)
    if not getattr(current_user, 'is_super_admin', False):
        if ar_content and ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this rotation schedule")

    await db.delete(sched)
    await db.commit()
    await invalidate_manifest(getattr(ar_content, "unique_id", None) if ar_content else None)
    return {"status": "deleted"}


# ---------------------------------------------------------------------------
# POST  /api/rotation/ar-content/{content_id}/sequence
# ---------------------------------------------------------------------------

@router.post("/ar-content/{content_id}/sequence")
async def set_rotation_sequence(
    content_id: int,
    payload: dict[str, Any],
    current_user=Depends(require_permission("schedule.manage")),
    db: AsyncSession = Depends(get_db),
):
    """Set or update the video sequence for a content's rotation schedule."""
    ar_content = await db.get(ARContent, content_id)
    if not ar_content:
        raise HTTPException(status_code=404, detail="AR content not found")

    if not getattr(current_user, 'is_super_admin', False):
        if ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")

    seq = payload.get("video_sequence")
    if not isinstance(seq, list) or not seq:
        raise HTTPException(
            status_code=400,
            detail="video_sequence must be a non-empty array of video IDs",
        )

    try:
        seq = [int(v) for v in seq if v is not None]
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="video_sequence must contain integer IDs")
    await validate_video_ids({"video_sequence": seq}, content_id, db)

    res = await db.execute(
        select(VideoRotationSchedule).where(
            VideoRotationSchedule.ar_content_id == content_id
        )
    )
    sched = res.scalars().first()
    if not sched:
        sched = VideoRotationSchedule(
            ar_content_id=content_id,
            rotation_type="daily_cycle",
            video_sequence=seq,
            current_index=0,
            is_active=True,
        )
        db.add(sched)
    else:
        sched.video_sequence = seq
        sched.current_index = 0

    await db.commit()
    await invalidate_manifest(getattr(ar_content, "unique_id", None))
    return {"status": "sequence_set", "count": len(seq)}


# ---------------------------------------------------------------------------
# GET  /api/rotation/ar-content/{content_id}/calendar
# ---------------------------------------------------------------------------

@router.get("/ar-content/{content_id}/calendar")
async def rotation_calendar(
    content_id: int,
    month: str,
    current_user=Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Planned video per day, resolved by the same engine as the viewer."""
    import calendar as cal_mod
    from datetime import datetime, time, timezone

    from app.services.video_scheduler import get_active_video, resolve_playback_timezone

    ar_content = await db.get(ARContent, content_id)
    if not ar_content:
        raise HTTPException(status_code=404, detail="AR content not found")

    if not getattr(current_user, 'is_super_admin', False):
        if ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")

    try:
        first_day = datetime.strptime(month + "-01", "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="month must be YYYY-MM")

    days_in_month = cal_mod.monthrange(first_day.year, first_day.month)[1]
    timezone_name = await resolve_playback_timezone(db)
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        tz = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        tz = timezone.utc

    calendar_map = []
    for day_number in range(1, days_in_month + 1):
        day = first_day.replace(day=day_number).date()
        # Resolve at local noon: a whole-day view must match the instant-based
        # playback engine, including exact schedule windows and expiry.
        local_noon = datetime.combine(day, time(12, 0), tzinfo=tz)
        result = await get_active_video(
            content_id, db, at=local_noon.astimezone(timezone.utc), timezone_name=str(tz)
        )
        video = result["video"] if result else None
        calendar_map.append({
            "date": day.isoformat(),
            "video_id": video.id if video else None,
            "title": video.filename if video else None,
            "source": result["source"] if result else None,
        })
    return {"month": month, "days": calendar_map}
