from datetime import datetime, date, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, or_, select, and_
from sqlalchemy.ext.asyncio import AsyncSession
import random
import structlog

from app.models.ar_content import ARContent
from app.models.video import Video
from app.models.video_schedule import VideoSchedule
from app.models.video_rotation_schedule import VideoRotationSchedule

logger = structlog.get_logger()


async def next_playback_boundary(ar_content_id: int, db: AsyncSession, expires_at: datetime,
                                 at: datetime | None = None) -> datetime | None:
    """Earliest potential time-driven change, without advancing playback state.

    Calendar rules are evaluated on local dates, so their next evaluation is
    midnight in the configured timezone (including DST). Manual/sequential
    changes have no predictable instant; clients must still check on opening.
    """
    name = await resolve_playback_timezone(db)
    now, local_date = playback_clock(at, name)
    candidates = [_ensure_utc(expires_at)]
    rule = await get_rotation_rule(ar_content_id, db)
    if rule and (rule.date_rules or rule.rotation_type in ("daily_cycle", "weekly_cycle", "random_daily")):
        candidates.append(datetime.combine(local_date + timedelta(days=1), time.min, ZoneInfo(name)).astimezone(timezone.utc))
    windows = (await db.execute(select(VideoSchedule.start_time, VideoSchedule.end_time)
        .join(Video, Video.id == VideoSchedule.video_id)
        .where(Video.ar_content_id == ar_content_id, Video.is_active.is_(True), VideoSchedule.status == "active"))).all()
    for start, end in windows:
        candidates.extend((_ensure_utc(start), _ensure_utc(end)))
    deadlines = (await db.execute(select(Video.subscription_end).where(
        Video.ar_content_id == ar_content_id, Video.is_active.is_(True), Video.subscription_end.is_not(None),
    ))).scalars().all()
    candidates.extend(_ensure_utc(value) for value in deadlines)
    return min((value for value in candidates if value is not None and value > now), default=None)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    """Ensure datetime is timezone-aware (UTC).

    Database columns that store naive datetimes are treated as UTC.
    Returns ``None`` unchanged.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


async def resolve_playback_timezone(db: AsyncSession) -> str:
    """The administrator-configured IANA timezone, defaulting to UTC.

    Calendar, simulator and real playback must resolve dates in the same
    timezone; fake/simple DB sessions used by unit tests simply get UTC.
    """
    if not hasattr(db, "bind"):
        return "UTC"
    try:
        from app.services.settings_service import SettingsService

        name = str(await SettingsService(db).get_setting_value("timezone", "UTC") or "UTC")
        ZoneInfo(name)
        return name
    except Exception:
        return "UTC"


def playback_clock(
    at: datetime | None = None,
    timezone_name: str | None = None,
) -> tuple[datetime, date]:
    """Return the UTC instant and the local calendar date used for selection.

    The local date drives date rules and cycles, while the UTC instant drives
    schedule windows and subscription checks. Keeping both in one place is what
    makes the playback simulator and the real manifest agree.
    """
    now = _ensure_utc(at) if at is not None else datetime.now(timezone.utc)
    tz = timezone.utc
    if timezone_name:
        try:
            tz = ZoneInfo(timezone_name)
        except (ZoneInfoNotFoundError, ValueError):
            tz = timezone.utc
    return now, now.astimezone(tz).date()


def compute_video_status(video: Video, now: datetime = None) -> str:
    """Compute video status based on subscription and active state."""
    if now is None:
        now = datetime.now(timezone.utc)
    else:
        now = _ensure_utc(now)
    
    if not video.is_active:
        return "inactive"
    
    sub_end = _ensure_utc(video.subscription_end)
    if sub_end and sub_end <= now:
        return "expired"
    
    if sub_end:
        days_remaining = (sub_end - now).days
        if days_remaining <= 7:
            return "expiring"
    
    return "active"


def compute_days_remaining(video: Video, now: datetime = None) -> int | None:
    """Compute days remaining until subscription expires."""
    if now is None:
        now = datetime.now(timezone.utc)
    else:
        now = _ensure_utc(now)
    
    sub_end = _ensure_utc(video.subscription_end)
    if not sub_end:
        logger.debug("no_subscription_end", video_id=video.id)
        return None
    
    if sub_end <= now:
        logger.debug("subscription_expired", video_id=video.id, expired_at=sub_end.isoformat())
        return 0
    
    days = (sub_end - now).days
    logger.debug("days_remaining", video_id=video.id, days=days)
    return days


async def get_active_video_schedule(video_id: int, db: AsyncSession, now: datetime = None) -> VideoSchedule | None:
    """Get the earliest active window, including overlapping legacy schedules."""
    now = _ensure_utc(now) if now is not None else datetime.now(timezone.utc)

    stmt = select(VideoSchedule).where(
        and_(
            VideoSchedule.video_id == video_id,
            VideoSchedule.start_time.isnot(None),
            VideoSchedule.end_time.isnot(None),
            VideoSchedule.start_time <= now,
            VideoSchedule.end_time >= now,
            VideoSchedule.status == "active"
        )
    )
    
    stmt = stmt.order_by(VideoSchedule.start_time.asc(), VideoSchedule.id.asc()).limit(1)
    result = await db.execute(stmt)
    schedule = result.scalar_one_or_none()

    if schedule:
        logger.debug("active_schedule_found", video_id=video_id, schedule_id=schedule.id)
    else:
        logger.debug("no_active_schedule", video_id=video_id)
    
    return schedule


async def get_videos_with_active_schedules(ar_content_id: int, db: AsyncSession, now: datetime = None) -> list[Video]:
    """Get all videos for AR content that have active schedules right now."""
    now = _ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    # Video.subscription_end is TIMESTAMP WITHOUT TIME ZONE (naive UTC), while
    # VideoSchedule.start_time/end_time are timezone-aware. asyncpg rejects a
    # mix, so bind each comparison with a matching value.
    now_naive = now.replace(tzinfo=None)

    # A scheduling window is only playable if the video's subscription is
    # still valid, and overlapping windows must resolve deterministically
    # instead of relying on whatever row the database happens to return first.
    # One row per video with the earliest *active* window start. GROUP BY
    # (instead of SELECT DISTINCT over joined windows) keeps ORDER BY legal on
    # PostgreSQL and removes duplicates from overlapping windows.
    active_windows = (
        select(
            VideoSchedule.video_id.label("video_id"),
            func.min(VideoSchedule.start_time).label("earliest_start_time"),
        )
        .where(
            VideoSchedule.start_time.isnot(None),
            VideoSchedule.end_time.isnot(None),
            VideoSchedule.start_time <= now,
            VideoSchedule.end_time >= now,
            VideoSchedule.status == "active",
        )
        .group_by(VideoSchedule.video_id)
        .subquery("active_windows")
    )

    stmt = (
        select(Video)
        .join(active_windows, active_windows.c.video_id == Video.id)
        .where(
            Video.ar_content_id == ar_content_id,
            Video.is_active.is_(True),
            or_(Video.subscription_end.is_(None), Video.subscription_end > now_naive),
        )
        .order_by(active_windows.c.earliest_start_time.asc(), Video.id.asc())
    )

    result = await db.execute(stmt)
    return list(result.scalars().all())


async def check_date_rules(
    rule: VideoRotationSchedule,
    check_date: date,
    db: AsyncSession,
    now: datetime | None = None,
) -> Video | None:
    """Check if there's a video scheduled for a specific date (highest priority).

    Supports both specific dates and recurring dates (e.g., every December 31).
    ``now`` is the instant being evaluated (the simulator may pass a future one).
    """
    if not rule.date_rules:
        logger.debug("no_date_rules", rule_id=rule.id)
        return None

    now = _ensure_utc(now) if now is not None else datetime.now(timezone.utc)

    for date_rule in rule.date_rules:
        rule_date_str = date_rule.get("date")
        if not rule_date_str:
            continue
        
        try:
            # Parse date (handle both "2025-12-31" and "2025-12-31T00:00:00")
            if "T" in rule_date_str:
                rule_date = datetime.fromisoformat(rule_date_str.replace("Z", "+00:00")).date()
            else:
                rule_date = date.fromisoformat(rule_date_str)
            
            # Check if dates match
            is_recurring = date_rule.get("recurring", False)
            
            if is_recurring:
                # For recurring dates, check month and day only
                if rule_date.month == check_date.month and rule_date.day == check_date.day:
                    video_id = date_rule.get("video_id")
                    if video_id:
                        video = await db.get(Video, video_id)
                        if video and video.is_active:
                            if not video.subscription_end or _ensure_utc(video.subscription_end) > now:
                                logger.info("recurring_date_rule_matched", rule_id=rule.id, video_id=video_id, date=str(check_date))
                                return video
            else:
                # Exact date match
                if rule_date == check_date:
                    video_id = date_rule.get("video_id")
                    if video_id:
                        video = await db.get(Video, video_id)
                        if video and video.is_active:
                            if not video.subscription_end or _ensure_utc(video.subscription_end) > now:
                                logger.info("date_rule_matched", rule_id=rule.id, video_id=video_id, date=str(check_date))
                                return video
        except (ValueError, TypeError) as e:
            logger.warning("invalid_date_rule", error=str(e), date_rule=date_rule)
            continue
    
    logger.debug("no_date_rule_matched", rule_id=rule.id, date=str(check_date))
    return None


async def get_daily_cycle_video(
    rule: VideoRotationSchedule,
    check_date: date,
    db: AsyncSession,
    now: datetime | None = None,
) -> Video | None:
    """Get video for daily cycle rotation (rotates every day)."""
    if not rule.video_sequence:
        logger.debug("no_video_sequence", rule_id=rule.id)
        return None

    now = _ensure_utc(now) if now is not None else datetime.now(timezone.utc)

    # Use day of year to determine index (ensures same video on same day)
    day_of_year = check_date.timetuple().tm_yday
    index = (day_of_year - 1) % len(rule.video_sequence)
    
    video_id = rule.video_sequence[index]
    if video_id:
        video = await db.get(Video, video_id)
        if video and video.is_active:
            if not video.subscription_end or _ensure_utc(video.subscription_end) > now:
                logger.info("daily_cycle_video_selected", rule_id=rule.id, video_id=video_id, day_of_year=day_of_year)
                return video
            else:
                logger.warning("daily_cycle_video_expired", rule_id=rule.id, video_id=video_id)
        else:
            logger.debug("daily_cycle_video_inactive_or_not_found", rule_id=rule.id, video_id=video_id)
    else:
        logger.debug("no_video_id_at_index", rule_id=rule.id, index=index)
    
    logger.debug("no_daily_cycle_video_found", rule_id=rule.id, date=str(check_date))
    return None


async def get_weekly_cycle_video(
    rule: VideoRotationSchedule,
    check_date: date,
    db: AsyncSession,
    now: datetime | None = None,
) -> Video | None:
    """Get video for weekly cycle rotation (different video for each day of week)."""
    if not rule.video_sequence:
        logger.debug("no_video_sequence", rule_id=rule.id)
        return None

    now = _ensure_utc(now) if now is not None else datetime.now(timezone.utc)

    # 0 = Monday, 6 = Sunday
    day_of_week = check_date.weekday()
    index = day_of_week % len(rule.video_sequence)
    
    video_id = rule.video_sequence[index]
    if video_id:
        video = await db.get(Video, video_id)
        if video and video.is_active:
            if not video.subscription_end or _ensure_utc(video.subscription_end) > now:
                logger.info("weekly_cycle_video_selected", rule_id=rule.id, video_id=video_id, day_of_week=day_of_week)
                return video
            else:
                logger.warning("weekly_cycle_video_expired", rule_id=rule.id, video_id=video_id)
        else:
            logger.debug("weekly_cycle_video_inactive_or_not_found", rule_id=rule.id, video_id=video_id)
    else:
        logger.debug("no_video_id_at_index", rule_id=rule.id, index=index)
    
    logger.debug("no_weekly_cycle_video_found", rule_id=rule.id, date=str(check_date))
    return None


async def get_random_daily_video(
    rule: VideoRotationSchedule,
    check_date: date,
    db: AsyncSession,
    now: datetime | None = None,
) -> Video | None:
    """Get random video for the day (seed-based for reproducibility)."""
    if not rule.video_sequence:
        logger.debug("no_video_sequence", rule_id=rule.id)
        return None

    now = _ensure_utc(now) if now is not None else datetime.now(timezone.utc)

    # Get all videos in sequence
    videos = []
    for video_id in rule.video_sequence:
        video = await db.get(Video, video_id)
        if video and video.is_active:
            if not video.subscription_end or _ensure_utc(video.subscription_end) > now:
                videos.append(video)
    
    if not videos:
        logger.debug("no_valid_videos_in_sequence", rule_id=rule.id)
        return None
    
    # Use seed for reproducibility (same date = same video)
    seed_str = f"{rule.random_seed or 'default'}_{check_date.isoformat()}"
    # A local RNG keeps concurrent requests and the simulator deterministic;
    # random.seed() mutates global process state and is not thread-safe.
    rng = random.Random(seed_str)

    # Weighted random selection if videos have rotation_weight. Nullable
    # weights are treated as 1 so random.choices cannot raise here.
    weights = [getattr(v, "rotation_weight", 1) or 1 for v in videos]
    selected = rng.choices(videos, weights=weights, k=1)[0]
    
    logger.info("random_daily_video_selected", rule_id=rule.id, video_id=selected.id, seed=seed_str)
    return selected


async def get_rotation_rule(ar_content_id: int, db: AsyncSession) -> VideoRotationSchedule | None:
    """Get the active rotation rule for AR content."""
    stmt = select(VideoRotationSchedule).where(
        and_(
            VideoRotationSchedule.ar_content_id == ar_content_id,
            VideoRotationSchedule.is_active.is_(True)
        )
    ).order_by(VideoRotationSchedule.created_at.desc())
    
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def get_default_video(ar_content: ARContent, db: AsyncSession, now: datetime = None) -> Video | None:
    """Get default video for AR content (active_video_id or first active video)."""
    now = _ensure_utc(now) if now is not None else datetime.now(timezone.utc)


    # Try active_video_id first
    if ar_content.active_video_id:
        video = await db.get(Video, ar_content.active_video_id)
        if video and video.is_active:
            if not video.subscription_end or _ensure_utc(video.subscription_end) > now:
                return video
    
    # Fallback to first active video
    stmt = select(Video).where(
        and_(
            Video.ar_content_id == ar_content.id,
            Video.is_active.is_(True)
        )
    ).order_by(Video.rotation_order.asc(), Video.id.asc())
    
    result = await db.execute(stmt)
    videos = list(result.scalars().all())
    
    for video in videos:
        if not video.subscription_end or _ensure_utc(video.subscription_end) > now:
            return video
    
    return None


async def get_next_rotation_video(ar_content: ARContent, db: AsyncSession, now: datetime = None) -> Video | None:
    """Get the next video based on rotation type and current state (legacy support).
    
    This function maintains backward compatibility with old rotation_type on Video level.
    """
    now = _ensure_utc(now) if now is not None else datetime.now(timezone.utc)


    # Get all active videos for this AR content, ordered by rotation_order
    stmt = select(Video).where(
        and_(
            Video.ar_content_id == ar_content.id,
            Video.is_active.is_(True)
        )
    ).order_by(Video.rotation_order.asc(), Video.id.asc())
    
    result = await db.execute(stmt)
    videos = list(result.scalars().all())
    
    # Filter out expired subscriptions
    active_videos = [
        v for v in videos
        if not v.subscription_end or _ensure_utc(v.subscription_end) > now
    ]
    
    if not active_videos:
        return None
    
    if ar_content.rotation_state is None:
        ar_content.rotation_state = 0
    
    current_index = ar_content.rotation_state % len(active_videos)
    
    # Handle different rotation types (legacy)
    if len(active_videos) == 1:
        return active_videos[0]
    
    # Get the first active video to determine rotation type
    rotation_type = active_videos[0].rotation_type
    
    if rotation_type == "none":
        return active_videos[0]
    elif rotation_type == "sequential":
        if current_index >= len(active_videos):
            return active_videos[-1]
        return active_videos[min(current_index, len(active_videos) - 1)]
    elif rotation_type == "cyclic":
        return active_videos[current_index % len(active_videos)]
    else:
        return active_videos[0]


async def get_active_video(
    ar_content_id: int,
    db: AsyncSession,
    override_date: date | None = None,
    at: datetime | None = None,
    timezone_name: str | None = None,
) -> dict[str, Any] | None:
    """Return the video that the server would play at ``at`` with metadata.

    This is the single source of truth for real playback, the playback
    simulator and the global calendar. It never mutates rotation state.

    Priority:
    1) Date-specific rules (holidays, special dates) - highest priority
    2) Video with currently active schedule window
    3) VideoRotationSchedule rule (new architecture)
    4) ARContent.active_video_id (if not expired)
    5) Legacy rotation-based selection (old architecture)
    6) Any active video (fallback)

    Args:
        ar_content_id: ID of AR content
        db: Database session
        override_date: Legacy date-only override (kept for existing callers)
        at: Optional instant to evaluate; defaults to now
        timezone_name: IANA timezone whose local date drives date rules
    """
    if timezone_name is None:
        timezone_name = await resolve_playback_timezone(db)
    now, clock_date = playback_clock(at, timezone_name)
    check_date = override_date or clock_date

    # Get AR content
    ar_content = await db.get(ARContent, ar_content_id)
    if not ar_content:
        logger.warning("ar_content_not_found", ar_content_id=ar_content_id)
        return None

    # 1) Check date-specific rules (highest priority - holidays, special dates)
    rotation_rule = await get_rotation_rule(ar_content_id, db)
    if rotation_rule and rotation_rule.date_rules:
        date_video = await check_date_rules(rotation_rule, check_date, db, now)
        # Defence in depth: a rule must never play another object's media.
        if date_video and getattr(date_video, "ar_content_id", ar_content_id) != ar_content_id:
            logger.warning("date_rule_cross_content_video", video_id=date_video.id, ar_content_id=ar_content_id)
            date_video = None
        if date_video:
            return {
                "video": date_video,
                "source": "date_rule",
                "schedule_id": None,
                "expires_in": compute_days_remaining(date_video, now)
            }

    # 2) Check for videos with active schedules (time windows)
    scheduled_videos = await get_videos_with_active_schedules(ar_content_id, db, now)
    if scheduled_videos:
        video = scheduled_videos[0]
        schedule = await get_active_video_schedule(video.id, db, now)
        return {
            "video": video,
            "source": "schedule",
            "schedule_id": schedule.id if schedule else None,
            "expires_in": compute_days_remaining(video, now)
        }

    # 3) Check VideoRotationSchedule rule (new architecture)
    # Use the normalized UTC instant, not the raw argument: ordinary viewer
    # calls pass no `at`, and would otherwise ignore time_of_day boundaries.
    rule_date = rotation_applies(rotation_rule, check_date, now, timezone_name) if rotation_rule else None
    if rotation_rule and rule_date is not None:
        video = None

        match rotation_rule.rotation_type:
            case "fixed":
                # Fixed video - use default_video_id
                if rotation_rule.default_video_id:
                    video = await db.get(Video, rotation_rule.default_video_id)
            
            case "date_specific":
                # Already checked above, but if no match, use default
                if rotation_rule.default_video_id:
                    video = await db.get(Video, rotation_rule.default_video_id)
            
            case "daily_cycle":
                video = await get_daily_cycle_video(rotation_rule, rule_date, db, now)

            case "weekly_cycle":
                video = await get_weekly_cycle_video(rotation_rule, rule_date, db, now)

            case "random_daily":
                video = await get_random_daily_video(rotation_rule, rule_date, db, now)
            
            case _:
                # Unknown type, use default
                if rotation_rule.default_video_id:
                    video = await db.get(Video, rotation_rule.default_video_id)
        
        # A rule must never reach into another AR object's media.
        if video and getattr(video, "ar_content_id", ar_content_id) != ar_content_id:
            logger.warning("rotation_video_cross_content", video_id=video.id, ar_content_id=ar_content_id)
            video = None

        if video and video.is_active:
            if not video.subscription_end or _ensure_utc(video.subscription_end) > now:
                expires_in = compute_days_remaining(video, now)
                return {
                    "video": video,
                    "source": "rotation_rule",
                    "schedule_id": None,
                    "expires_in": expires_in
                }

    # 4) ARContent.active_video_id (if not expired)
    if ar_content.active_video_id:
        video = await db.get(Video, ar_content.active_video_id)
        if video and video.is_active:
            if not video.subscription_end or _ensure_utc(video.subscription_end) > now:
                expires_in = compute_days_remaining(video, now)
                return {
                    "video": video,
                    "source": "active_default",
                    "schedule_id": None,
                    "expires_in": expires_in
                }

    # 5) Legacy rotation-based selection (backward compatibility)
    rotation_video = await get_next_rotation_video(ar_content, db, now)
    if rotation_video:
        expires_in = compute_days_remaining(rotation_video, now)
        return {
            "video": rotation_video,
            "source": "rotation",
            "schedule_id": None,
            "expires_in": expires_in
        }

    # 6) Fallback: any active video
    stmt_any = select(Video).where(
        and_(
            Video.ar_content_id == ar_content_id,
            Video.is_active.is_(True)
        )
    ).order_by(Video.rotation_order.asc(), Video.id.asc())
    
    result_any = await db.execute(stmt_any)
    fallback_video = result_any.scalar_one_or_none()
    
    if fallback_video:
        if not fallback_video.subscription_end or _ensure_utc(fallback_video.subscription_end) > now:
            expires_in = compute_days_remaining(fallback_video, now)
            return {
                "video": fallback_video,
                "source": "fallback",
                "schedule_id": None,
                "expires_in": expires_in
            }

    return None


def rotation_applies(
    rule: VideoRotationSchedule,
    check_date: date,
    at: datetime | None,
    timezone_name: str | None,
) -> date | None:
    """Return the cycle date, or ``None`` when a rule is inactive today.

    ``day_of_week`` / ``day_of_month`` limit a rotation to selected days;
    ``time_of_day`` moves the rotation boundary so a daily cycle changes at,
    e.g., 09:00 local time instead of midnight.
    """
    rule_date = check_date
    time_of_day = getattr(rule, "time_of_day", None)
    if time_of_day is not None and at is not None:
        at = _ensure_utc(at)
        try:
            if isinstance(time_of_day, str):
                hour, minute = (int(part) for part in time_of_day.split(":")[:2])
            else:
                hour, minute = time_of_day.hour, time_of_day.minute
            try:
                tz = ZoneInfo(timezone_name) if timezone_name else timezone.utc
            except (ZoneInfoNotFoundError, ValueError):
                tz = timezone.utc
            local = at.astimezone(tz)
            if (local.hour, local.minute) < (hour, minute):
                rule_date = check_date - timedelta(days=1)
        except (ValueError, TypeError, AttributeError):
            pass

    # Day filters apply to the same local "rotation day" used by the cycles.
    day_of_week = getattr(rule, "day_of_week", None)
    if day_of_week is not None and int(day_of_week) != rule_date.weekday():
        return None
    day_of_month = getattr(rule, "day_of_month", None)
    if day_of_month is not None and int(day_of_month) != rule_date.day:
        return None
    return rule_date


def playback_explanations(result: dict[str, Any] | None, check_date: date) -> list[str]:
    """Human-readable, stable reason codes for the playback simulator."""
    if not result:
        return ["no playable video for this AR object at the requested time"]

    video = result["video"]
    source = result["source"]
    reasons = [f"rule source: {source}"]
    if source == "date_rule":
        reasons.append(f"date rule matched {check_date.isoformat()}")
    elif source == "schedule":
        reasons.append("an active schedule window covers this instant")
    elif source == "rotation_rule":
        reasons.append("active rotation rule selected the video")
    elif source == "active_default":
        reasons.append("no rule matched; active video used")
    elif source == "rotation":
        reasons.append("legacy rotation state used")
    elif source == "fallback":
        reasons.append("fallback to first playable video")

    reasons.append("video is active" if getattr(video, "is_active", True) else "video is inactive")
    end = getattr(video, "subscription_end", None)
    if end is None:
        reasons.append("no subscription limit")
    elif result.get("expires_in") is not None and result["expires_in"] <= 0:
        reasons.append("subscription expired")
    else:
        reasons.append(f"subscription valid ({result.get('expires_in')} days left)")
    return reasons


async def update_rotation_state(ar_content: ARContent, db: AsyncSession) -> None:
    """Update the rotation state for sequential/cyclic rotation (legacy support)."""
    from sqlalchemy import select, and_
    from app.models.video import Video
    
    # Get active videos to check rotation type and count
    stmt = select(Video).where(
        and_(
            Video.ar_content_id == ar_content.id,
            Video.is_active.is_(True)
        )
    ).order_by(Video.rotation_order.asc(), Video.id.asc())
    
    result = await db.execute(stmt)
    active_videos = list(result.scalars().all())
    
    if not active_videos:
        return
    
    rotation_type = active_videos[0].rotation_type
    
    def next_state(current: int) -> int | None:
        if rotation_type == "sequential":
            return current + 1 if current < len(active_videos) - 1 else None
        if rotation_type == "cyclic":
            return (current + 1) % max(len(active_videos), 1)
        return None

    if not hasattr(db, "bind"):
        # Simple fake sessions in unit tests have no dialect/bind.
        candidate = next_state(ar_content.rotation_state or 0)
        if candidate is not None:
            ar_content.rotation_state = candidate
        await db.commit()
        return

    # Optimistic compare-and-swap: concurrent requests cannot lose an advance.
    from sqlalchemy import update

    for _ in range(5):
        await db.refresh(ar_content, ["rotation_state"])
        current = ar_content.rotation_state or 0
        candidate = next_state(current)
        if candidate is None:
            return
        result = await db.execute(
            update(ARContent)
            .where(ARContent.id == ar_content.id, ARContent.rotation_state == current)
            .values(rotation_state=candidate)
        )
        await db.commit()
        if (result.rowcount or 0) == 1:
            ar_content.rotation_state = candidate
            return
    logger.warning("rotation_state_contention", ar_content_id=ar_content.id)
