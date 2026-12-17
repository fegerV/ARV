import asyncio
import hashlib
import json
import re
from pathlib import Path
from typing import Optional
from urllib.parse import quote
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from datetime import datetime, timezone, timedelta

from app.core.config import settings
from app.core.database import get_db
from app.models.ar_content import ARContent
from app.models.ar_view_session import ARViewSession
from app.models.analytics_event import AnalyticsEvent
from app.models.company import Company
from app.schemas.viewer import VIEWER_MANIFEST_VERSION, ViewerManifestResponse, ViewerManifestVideo
from app.services.manifest_cache import get_manifest, set_manifest, invalidate_manifest
from app.services.video_scheduler import get_active_video, update_rotation_state, next_playback_boundary
from app.utils.ar_content import build_public_url
from app.utils.signed_urls import sign_media_url
from app.core.storage_providers import get_provider_for_company

logger = structlog.get_logger()
router = APIRouter()

# ── Demo mode (content from server, no DB) ─────────────────────────────
_DEMO_ID_PATTERN = re.compile(r"^demo_([1-5])$")
_DEMO_COUNT = 5


def _parse_demo_index(unique_id: str) -> int | None:
    """Return 1..5 if unique_id is demo_1..demo_5, else None."""
    m = _DEMO_ID_PATTERN.match(unique_id.strip())
    return int(m.group(1)) if m else None


def _demo_storage_dir(index: int) -> Path:
    """Path to storage/Demo/demo_N/ directory."""
    return Path(settings.STORAGE_BASE_PATH) / "Demo" / f"demo_{index}"


def _demo_file_exists(index: int) -> tuple[bool, bool]:
    """Return (marker_exists, video_exists)."""
    d = _demo_storage_dir(index)
    marker = (d / "marker.jpg").exists() or (d / "marker.png").exists()
    video = (d / "video.mp4").exists()
    return marker, video


def _demo_marker_path(index: int) -> Path | None:
    """Path to marker file for demo_N."""
    d = _demo_storage_dir(index)
    for name in ("marker.jpg", "marker.png"):
        p = d / name
        if p.exists():
            return p
    return None


def _demo_video_path(index: int) -> Path | None:
    """Path to video file for demo_N."""
    p = _demo_storage_dir(index) / "video.mp4"
    return p if p.exists() else None


def _demo_relative_url(path: Path) -> str:
    """Convert absolute path to /storage/... URL path."""
    base = Path(settings.STORAGE_BASE_PATH).resolve()
    try:
        rel = path.resolve().relative_to(base)
        return "/storage/" + str(rel).replace("\\", "/")
    except ValueError:
        return ""


async def _build_demo_manifest(demo_index: int) -> JSONResponse:
    """Build manifest for demo_N from server storage (no DB, no Redis)."""
    marker_path = _demo_marker_path(demo_index)
    video_path = _demo_video_path(demo_index)
    if not marker_path or not video_path:
        raise HTTPException(
            status_code=404,
            detail="Demo content not found. Upload marker.jpg and video.mp4 to storage/Demo/demo_N/",
        )
    marker_url = _absolute_url(_demo_relative_url(marker_path))
    video_url = _absolute_url(_demo_relative_url(video_path))
    unique_id = f"demo_{demo_index}"
    payload = {
        "manifest_version": VIEWER_MANIFEST_VERSION,
        "unique_id": unique_id,
        "order_number": f"Demo {demo_index}",
        "marker_image_url": marker_url,
        "photo_url": marker_url,
        "video": {
            "id": demo_index,
            "title": f"Demo {demo_index}",
            "video_url": video_url,
            "thumbnail_url": None,
            "duration": None,
            "width": None,
            "height": None,
            "mime_type": None,
            "selection_source": "fallback",
            "schedule_id": None,
            "expires_in_days": None,
            "selected_at": datetime.now(timezone.utc).isoformat(),
        },
        "expires_at": "2099-12-31T23:59:59Z",
        "status": "active",
    }
    logger.info(
        "viewer_manifest_demo_served",
        unique_id=unique_id,
        marker_url=marker_url,
        video_url=video_url,
    )
    return JSONResponse(
        content=payload,
        headers=_manifest_headers(payload, "DEMO"),
    )


def _manifest_etag(payload: dict) -> str:
    """Stable validator for the playback-relevant parts of a manifest.

    Additive header: older V-Portal versions ignore it, newer ones can send
    ``If-None-Match`` instead of relying on the 30 s Redis TTL alone.
    """
    video = payload.get("video") or {}
    identity = {
        "manifest_version": payload.get("manifest_version"),
        "unique_id": payload.get("unique_id"),
        "marker_image_url": payload.get("marker_image_url"),
        "expires_at": payload.get("expires_at"),
        "status": payload.get("status"),
        "video_id": video.get("id"),
        "video_url": video.get("video_url"),
        "thumbnail_url": video.get("thumbnail_url"),
        "selection_source": video.get("selection_source"),
        "schedule_id": video.get("schedule_id"),
        "video_revision": video.get("video_revision"),
        "marker_revision": payload.get("marker_revision"),
        "offline_valid_until": payload.get("offline_valid_until"),
    }
    digest = hashlib.sha256(
        json.dumps(identity, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:24]
    return f'W/"{digest}"'


def _manifest_headers(payload: dict, cache_state: str) -> dict[str, str]:
    return {
        "X-Manifest-Version": VIEWER_MANIFEST_VERSION,
        "X-Cache": cache_state,
        "ETag": _manifest_etag(payload),
        # Match the server-side TTL so clients do not hold a decision longer
        # than the admin cache does.
        # Dynamic history switching must not be replayed by an HTTP cache.
        "Cache-Control": "private, no-store",
    }


# ── Manifest cache helpers ───────────────────────────────────────────
# Kept as local wrappers so existing tests can monkeypatch them, while the
# implementation lives in a service shared with the admin mutation routes.
async def _get_cached_manifest(unique_id: str) -> dict | None:
    """Return cached manifest dict or None."""
    return await get_manifest(unique_id)


async def _set_cached_manifest(unique_id: str, payload: dict) -> None:
    """Store manifest dict in Redis with TTL."""
    await set_manifest(unique_id, payload)


def _is_yadisk_ref(path_or_url: str | None) -> bool:
    """Check if a stored path is a ``yadisk://`` reference."""
    return bool(path_or_url and str(path_or_url).startswith("yadisk://"))


def _yadisk_relative(ref: str) -> str:
    """Extract relative path from ``yadisk://slug/project/001/file``."""
    return ref.replace("yadisk://", "", 1)


def _absolute_url(relative_path: str) -> str:
    """Build absolute URL from relative path (e.g. /storage/...).

    Local ``/storage/...`` paths are signed so the resulting URL can be
    fetched without a session while remaining bound to that exact path.
    """
    base = settings.PUBLIC_URL.rstrip("/")
    path = (relative_path or "").strip()
    if not path:
        return base
    if path.startswith("http://") or path.startswith("https://"):
        url = path
    else:
        url = f"{base}{path}" if path.startswith("/") else f"{base}/{path}"
    return sign_media_url(url) or url


def _yadisk_proxy_url(yadisk_ref: str, company_id: int) -> str:
    """Convert yadisk:// ref to a signed proxy URL when direct resolution failed."""
    from app.utils.signed_urls import build_yd_file_url

    relative = _yadisk_relative(yadisk_ref)
    return build_yd_file_url(relative, company_id)


def _photo_url_from_ar_content(ar_content: ARContent) -> str | None:
    """Get photo URL (relative or yadisk://) from ARContent."""
    url = ar_content.photo_url
    # For yadisk:// references, just return as-is (will be resolved later)
    if _is_yadisk_ref(url) or _is_yadisk_ref(ar_content.photo_path):
        return url
    if ar_content.photo_path:
        try:
            p = Path(ar_content.photo_path)
            path_abs = p if p.is_absolute() else Path(settings.STORAGE_BASE_PATH) / ar_content.photo_path
            url = build_public_url(path_abs)
        except Exception:
            pass
    return url


def _marker_preview_url_from_ar_content(ar_content: ARContent) -> str | None:
    """Get lightweight marker preview URL used on landing page."""
    preview = ar_content.thumbnail_url
    # For yadisk:// references, return as-is (resolved later).
    if _is_yadisk_ref(preview):
        return preview

    if not preview and ar_content.photo_path:
        try:
            photo_path = Path(ar_content.photo_path)
            photo_abs = photo_path if photo_path.is_absolute() else Path(settings.STORAGE_BASE_PATH) / photo_path
            preview = build_public_url(photo_abs.parent / "thumbnail.webp")
        except Exception:
            preview = None

    if not preview:
        preview = _photo_url_from_ar_content(ar_content)
    return preview


async def get_viewer_landing_data(
    unique_id: str,
    db: AsyncSession,
) -> dict | None:
    """Get photo_url and video_url for the /view/{unique_id} landing page (Level 3 fallback).

    Lenient: does not require marker_status. Returns None if content not found or invalid.
    Supports demo_1..demo_5 (content from server storage).
    """
    demo_index = _parse_demo_index(unique_id)
    if demo_index is not None:
        marker_path = _demo_marker_path(demo_index)
        video_path = _demo_video_path(demo_index)
        if not marker_path or not video_path:
            return None
        photo_url = _absolute_url(_demo_relative_url(marker_path))
        video_url = _absolute_url(_demo_relative_url(video_path))
        return {
            "photo_url": photo_url,
            "preview_url": photo_url,
            "video_url": video_url,
            "order_number": f"Demo {demo_index}",
        }

    stmt = select(ARContent).where(ARContent.unique_id == unique_id)
    res = await db.execute(stmt)
    ar_content = res.scalar_one_or_none()
    if not ar_content:
        return None
    creation = ar_content.created_at.replace(tzinfo=None) if ar_content.created_at.tzinfo else ar_content.created_at
    expiry_date = creation + timedelta(days=ar_content.duration_years * 365)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if now > expiry_date:
        return None
    if ar_content.status not in ("active", "ready"):
        return None
    photo_url_rel = _photo_url_from_ar_content(ar_content)
    if not photo_url_rel:
        return None
    preview_url_rel = _marker_preview_url_from_ar_content(ar_content) or photo_url_rel
    video_result = await get_active_video(ar_content.id, db)
    if not video_result:
        return None
    video = video_result["video"]
    resolved_photo = photo_url_rel
    resolved_preview = preview_url_rel
    resolved_video = video.video_url
    company: Company | None = None
    if ar_content.company_id:
        company = await db.get(Company, ar_content.company_id)
    if company and company.storage_provider == "yandex_disk":
        if _is_yadisk_ref(resolved_photo):
            resolved_photo = _yadisk_proxy_url(resolved_photo, company.id)
        if _is_yadisk_ref(resolved_preview):
            resolved_preview = _yadisk_proxy_url(resolved_preview, company.id)
        if _is_yadisk_ref(resolved_video):
            resolved_video = _yadisk_proxy_url(resolved_video, company.id)
    if _is_yadisk_ref(resolved_photo) or _is_yadisk_ref(resolved_video):
        logger.warning(
            "viewer_yadisk_unresolved",
            unique_id=unique_id,
            has_company=company is not None,
            photo_still_yadisk=_is_yadisk_ref(resolved_photo),
            video_still_yadisk=_is_yadisk_ref(resolved_video or ""),
        )
    photo_url_abs = _absolute_url(resolved_photo)
    preview_url_abs = _absolute_url(resolved_preview)
    video_url_abs = _absolute_url(resolved_video or "") if resolved_video else None
    logger.info(
        "viewer_landing_data",
        unique_id=unique_id,
        photo_url=photo_url_abs,
        preview_url=preview_url_abs,
        video_url=video_url_abs,
    )
    return {
        "photo_url": photo_url_abs,
        "preview_url": preview_url_abs,
        "video_url": video_url_abs,
        "order_number": ar_content.order_number or "AR",
    }


async def _resolve_yd_url(url_or_path: str | None, company: Company) -> str | None:
    """Resolve a ``yadisk://`` reference to a stable proxy URL.

    Returns a server-side proxy URL so the manifest does not expose
    expiring Yandex Disk download links.  The proxy streams the file
    on demand and stays valid as long as the company token is valid.
    """
    if not url_or_path:
        return url_or_path
    if not _is_yadisk_ref(url_or_path):
        return url_or_path
    try:
        provider = await get_provider_for_company(company)
        from app.core.yandex_disk_provider import YandexDiskStorageProvider

        if isinstance(provider, YandexDiskStorageProvider):
            relative = _yadisk_relative(url_or_path)
            download_url = await provider.get_download_url(relative)
            if download_url:
                from app.utils.signed_urls import build_yd_file_url

                return build_yd_file_url(relative, company.id)
    except Exception as exc:
        logger.error("yd_resolve_url_failed", path=url_or_path, error=str(exc))

    # Fallback: if Yandex Disk is not available, try local storage
    try:
        relative = _yadisk_relative(url_or_path)
        local_path = Path(settings.STORAGE_BASE_PATH) / "VertexAR" / relative
        if local_path.exists():
            return build_public_url(local_path)
    except Exception:
        pass

    return None


@router.get("/viewer/{ar_content_id}/active-video")
async def get_viewer_active_video(ar_content_id: int, db: AsyncSession = Depends(get_db)):
    """Get the active video for AR content viewer with metadata.

    This endpoint implements the video selection logic with priority:
    1. Date-specific rules (holidays, special dates) - highest priority
    2. Video with active schedule window
    3. VideoRotationSchedule rule (fixed, daily_cycle, weekly_cycle, random_daily)
    4. ARContent.active_video_id (if not expired)
    5. Legacy rotation (sequential/cyclic)
    6. Any active video (fallback)

    Skips videos with expired subscriptions.
    """
    # Verify AR content exists and is active
    ar_content = await db.get(ARContent, ar_content_id)
    if not ar_content:
        raise HTTPException(status_code=404, detail="AR content not found")

    # Check if AR content is active (status should be "active" or "ready")
    if ar_content.status not in ["active", "ready"]:
        raise HTTPException(status_code=404, detail="AR content is not active")

    # Get the active video using the scheduler service
    video_result = await get_active_video(ar_content_id, db)

    if not video_result:
        raise HTTPException(status_code=404, detail="No playable videos available for this AR content")

    video = video_result["video"]
    source = video_result["source"]
    schedule_id = video_result.get("schedule_id")
    expires_in = video_result.get("expires_in")

    # Update rotation state if video was selected via legacy rotation (sequential/cyclic)
    # New rotation types (daily_cycle, weekly_cycle, etc.) don't need state updates
    if source == "rotation" and hasattr(video, "rotation_type") and video.rotation_type in ["sequential", "cyclic"]:
        await update_rotation_state(ar_content, db)

    # Build response with video metadata and selection info
    response = {
        "id": video.id,
        "title": video.filename,  # Use filename as title
        "video_url": sign_media_url(video.video_url),
        "preview_url": sign_media_url(video.preview_url),
        "thumbnail_url": sign_media_url(video.preview_url),
        "duration": video.duration,
        "width": video.width,
        "height": video.height,
        "mime_type": video.mime_type,
        # Selection metadata
        "selection_source": source,  # 'schedule', 'active_default', 'rotation', 'fallback'
        "schedule_id": schedule_id,
        "expires_in_days": expires_in,
        # Video state info
        "is_active": video.is_active,
        "rotation_type": video.rotation_type,
        "subscription_end": video.subscription_end,
        # Timestamps
        "selected_at": datetime.now(timezone.utc).isoformat(),
        "video_created_at": video.created_at.isoformat() if video.created_at else None,
    }

    return response


@router.get("/ar/{unique_id}/active-video")
async def get_viewer_active_video_by_unique_id(unique_id: str, db: AsyncSession = Depends(get_db)):
    """Get the active video for AR viewer by ARContent.unique_id."""
    stmt = select(ARContent).where(ARContent.unique_id == unique_id)
    res = await db.execute(stmt)
    ar_content = res.scalar_one_or_none()

    if not ar_content or ar_content.status not in ["active", "ready"]:
        raise HTTPException(status_code=404, detail="AR content not found or not active")

    video_result = await get_active_video(ar_content.id, db)
    if not video_result:
        raise HTTPException(status_code=404, detail="No playable videos available for this AR content")

    video = video_result["video"]
    source = video_result["source"]
    schedule_id = video_result.get("schedule_id")
    expires_in = video_result.get("expires_in")

    # Update rotation state if video was selected via legacy rotation (sequential/cyclic)
    # New rotation types (daily_cycle, weekly_cycle, date_rule, etc.) don't need state updates
    if source == "rotation" and hasattr(video, "rotation_type") and video.rotation_type in ["sequential", "cyclic"]:
        await update_rotation_state(ar_content, db)

    return {
        "id": video.id,
        "title": video.filename,  # Use filename as title
        "video_url": sign_media_url(video.video_url),
        "preview_url": sign_media_url(video.preview_url),
        "thumbnail_url": sign_media_url(video.preview_url),
        "duration": video.duration,
        "width": video.width,
        "height": video.height,
        "mime_type": video.mime_type,
        "selection_source": source,
        "schedule_id": schedule_id,
        "expires_in_days": expires_in,
        "is_active": video.is_active,
        "rotation_type": video.rotation_type,
        "subscription_end": video.subscription_end,
        "selected_at": datetime.now(timezone.utc).isoformat(),
        "video_created_at": video.created_at.isoformat() if video.created_at else None,
    }


@router.get("/demo/list")
async def get_demo_list():
    """Return list of 5 demos for the intro screen (unique_id, title, marker_image_url)."""
    items = []
    for i in range(1, _DEMO_COUNT + 1):
        marker_path = _demo_marker_path(i)
        if marker_path:
            url_path = _demo_relative_url(marker_path)
            marker_url = _absolute_url(url_path) if url_path else None
        else:
            marker_url = None
        items.append({
            "unique_id": f"demo_{i}",
            "title": f"Демо {i}",
            "marker_image_url": marker_url,
        })
    return {"demos": items}


@router.get("/ar/{unique_id}/check")
async def get_viewer_content_check(
    unique_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Check if AR content is available for viewing without incrementing view count.
    Returns content_available and optional reason. Use before showing UI or fetching full manifest.
    """
    demo_index = _parse_demo_index(unique_id)
    if demo_index is not None:
        marker_ok, video_ok = _demo_file_exists(demo_index)
        if marker_ok and video_ok:
            logger.info("viewer_check_demo_ok", unique_id=unique_id)
            return {"content_available": True}
        logger.info(
            "viewer_check_demo_files_missing",
            unique_id=unique_id,
            marker_ok=marker_ok,
            video_ok=video_ok,
        )
        return {"content_available": False, "reason": "not_found"}

    try:
        UUID(unique_id)
    except (ValueError, TypeError):
        logger.info("viewer_check_invalid_id", unique_id=unique_id)
        return {"content_available": False, "reason": "invalid_unique_id"}

    stmt = select(ARContent).where(ARContent.unique_id == unique_id)
    res = await db.execute(stmt)
    ar_content = res.scalar_one_or_none()
    if not ar_content:
        logger.info("viewer_check_not_found", unique_id=unique_id)
        return {"content_available": False, "reason": "not_found"}

    creation = ar_content.created_at.replace(tzinfo=None) if ar_content.created_at.tzinfo else ar_content.created_at
    expiry_date = creation + timedelta(days=ar_content.duration_years * 365)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if now > expiry_date:
        logger.info("viewer_check_expired", unique_id=unique_id)
        return {"content_available": False, "reason": "subscription_expired"}

    if ar_content.status not in ["active", "ready"]:
        logger.info("viewer_check_not_active", unique_id=unique_id, status=ar_content.status)
        return {"content_available": False, "reason": "content_not_active"}

    if not (ar_content.photo_url or ar_content.photo_path):
        logger.info("viewer_check_no_photo", unique_id=unique_id)
        return {"content_available": False, "reason": "marker_image_not_available"}

    if (ar_content.marker_status or "").strip().lower() not in ("ready", "low_quality"):
        logger.info(
            "viewer_check_marker_not_ready",
            unique_id=unique_id,
            marker_status=ar_content.marker_status,
        )
        return {"content_available": False, "reason": "marker_still_generating"}

    try:
        video_result = await get_active_video(ar_content.id, db)
    except Exception as exc:
        logger.error(
            "viewer_check_video_query_failed",
            unique_id=unique_id,
            ar_content_id=ar_content.id,
            error=str(exc),
            exc_info=True,
        )
        video_result = None

    if not video_result:
        logger.info("viewer_check_no_video", unique_id=unique_id, ar_content_id=ar_content.id)
        return {"content_available": False, "reason": "no_playable_video"}

    logger.info("viewer_check_ok", unique_id=unique_id, ar_content_id=ar_content.id)
    return {"content_available": True}


@router.get("/ar/{unique_id}/manifest", response_model=ViewerManifestResponse)
async def get_viewer_manifest(
    unique_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    observe: bool = False,
):
    """Get viewer manifest for Android ARCore app.

    Returns marker image URL (photo), active video, expiry date;
    increments ``views_count`` and creates an ``ARViewSession`` for analytics.
    Supports demo_1..demo_5 (content from server storage, no DB).
    """
    demo_index = _parse_demo_index(unique_id)
    if demo_index is not None:
        return await _build_demo_manifest(demo_index)

    try:
        UUID(unique_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid unique_id format")

    # ── Try Redis cache first (views counting is best-effort anyway) ──
    cached = None if observe else await _get_cached_manifest(unique_id)
    if cached:
        # Record view asynchronously even on cache hit
        try:
            stmt = select(ARContent).where(ARContent.unique_id == unique_id)
            res = await db.execute(stmt)
            ar_content = res.scalar_one_or_none()
            if ar_content:
                await _record_view(ar_content, request, db)
        except Exception:
            pass  # best-effort
        return JSONResponse(
            content=cached,
            headers=_manifest_headers(cached, "HIT"),
        )

    try:
        if observe:
            return await _build_manifest(unique_id, request, db, observe=True)
        return await _build_manifest(unique_id, request, db)
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(
            "viewer_manifest_unhandled",
            unique_id=unique_id,
            error=str(exc),
            error_type=type(exc).__name__,
            exc_info=True,
        )
        raise HTTPException(
            status_code=500,
            # Log the internals, return a stable public message: exception
            # text can contain storage paths and upstream provider details.
            detail="Manifest generation failed",
        )


async def _build_manifest(
    unique_id: str,
    request: Request,
    db: AsyncSession,
    observe: bool = False,
) -> JSONResponse:
    """Core manifest builder extracted for clean error handling."""
    stmt = select(ARContent).where(ARContent.unique_id == unique_id)
    res = await db.execute(stmt)
    ar_content = res.scalar_one_or_none()
    if not ar_content:
        raise HTTPException(status_code=404, detail="AR content not found")

    # Load company explicitly to avoid MissingGreenlet from lazy-loading
    # a relationship in async context (selectinload is unreliable here).
    company: Company | None = None
    if ar_content.company_id:
        company = await db.get(Company, ar_content.company_id)

    creation = ar_content.created_at.replace(tzinfo=None) if ar_content.created_at.tzinfo else ar_content.created_at
    expiry_date = creation + timedelta(days=ar_content.duration_years * 365)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if now > expiry_date:
        raise HTTPException(status_code=403, detail="AR content subscription has expired")

    if ar_content.status not in ("active", "ready"):
        raise HTTPException(status_code=400, detail="AR content is not active or ready")

    photo_url_rel = _photo_url_from_ar_content(ar_content)
    if not photo_url_rel:
        raise HTTPException(status_code=400, detail="Photo (marker image) not available")

    if (ar_content.marker_status or "").strip().lower() not in ("ready", "low_quality"):
        raise HTTPException(
            status_code=400,
            detail="Marker is still being generated, try again later",
        )

    # ── Active video selection ────────────────────────────────────────
    video_result = await get_active_video(ar_content.id, db)
    if not video_result:
        raise HTTPException(status_code=400, detail="No playable videos available for this AR content")

    video = video_result["video"]
    source = video_result["source"]
    schedule_id = video_result.get("schedule_id")
    expires_in = video_result.get("expires_in")

    if not observe and source == "rotation" and getattr(video, "rotation_type", None) in ("sequential", "cyclic"):
        await update_rotation_state(ar_content, db)
        # The cached manifest still holds the pre-advance video; drop it so the
        # next request cannot replay a stale history step.
        await invalidate_manifest(getattr(ar_content, "unique_id", None))

    # ── Resolve Yandex Disk yadisk:// references (in parallel) ──────
    # IMPORTANT: use local variables instead of mutating ORM fields.
    # Mutating video.video_url would persist the temporary download URL
    # back to the database on the next session commit, overwriting the
    # stable yadisk:// reference and causing expired-URL errors later.
    #
    # All YD resolves run concurrently via asyncio.gather() to cut
    # manifest latency from ~1.5s (3 sequential HTTP calls) to ~0.5s.
    resolved_photo = photo_url_rel
    resolved_video = video.video_url
    resolved_preview = video.preview_url

    if company:
        yd_tasks: list[tuple[str, str]] = []  # (field_name, yadisk_ref)
        if _is_yadisk_ref(resolved_photo):
            yd_tasks.append(("photo", resolved_photo))
        if _is_yadisk_ref(resolved_video):
            yd_tasks.append(("video", resolved_video))
        if _is_yadisk_ref(resolved_preview):
            yd_tasks.append(("preview", resolved_preview))

        if yd_tasks:
            results = await asyncio.gather(
                *(_resolve_yd_url(ref, company) for _, ref in yd_tasks),
            )
            for (field_name, _original), result in zip(yd_tasks, results):
                if result is None:
                    continue
                if field_name == "photo":
                    resolved_photo = result
                elif field_name == "video":
                    resolved_video = result
                elif field_name == "preview":
                    resolved_preview = result

    # ── Build absolute URLs ──────────────────────────────────────────
    if not resolved_photo:
        raise HTTPException(status_code=404, detail="Marker image not available")
    marker_image_url = _absolute_url(resolved_photo)
    photo_url_abs = _absolute_url(resolved_photo)
    
    if not resolved_video:
        raise HTTPException(status_code=404, detail="Video not found for this AR content")
    video_url_abs = _absolute_url(resolved_video)
    thumbnail_url_abs = _absolute_url(resolved_preview) if resolved_preview else None

    # ── Extract ALL ORM data into plain values BEFORE _record_view ──
    # _record_view may rollback on failure which expires every ORM object
    # in the session, making subsequent attribute access raise MissingGreenlet.
    video_id = video.id
    video_title = video.filename or "video"
    video_duration = video.duration
    video_width = video.width
    video_height = video.height
    video_mime = video.mime_type
    ar_order_number = ar_content.order_number or ""
    ar_status = ar_content.status or "ready"
    ar_content_id = ar_content.id
    expires_at_str = expiry_date.isoformat() if hasattr(expiry_date, "isoformat") else str(expiry_date)

    # Read all offline metadata before the commit below expires ORM instances.
    video_size_bytes = getattr(video, "size_bytes", None)
    # Missing hashes remain null until ingestion/backfill establishes byte identity.
    # Counters, filenames, schedules and signed URLs are not file versions.
    video_revision = getattr(video, "checksum", None)
    marker_revision = getattr(ar_content, "marker_checksum", None)
    marker_size_bytes = getattr(ar_content, "marker_size_bytes", None)
    video_subscription_end = getattr(video, "subscription_end", None)
    offline_until = expiry_date
    if video_subscription_end is not None:
        candidate = video_subscription_end.replace(tzinfo=None) if video_subscription_end.tzinfo else video_subscription_end
        if candidate < offline_until:
            offline_until = candidate
    offline_valid_until = offline_until.isoformat() if hasattr(offline_until, "isoformat") else str(offline_until)
    next_change_at = await next_playback_boundary(ar_content_id, db, expiry_date)

    # ── Increment views & create analytics session (best-effort) ─────
    # MUST happen after all ORM attribute reads above.
    if not observe:
        await _record_view(ar_content, request, db)

    # ── Assemble response (uses only plain Python values) ────────────
    video_payload = ViewerManifestVideo(
        id=video_id,
        title=video_title,
        video_url=video_url_abs,
        thumbnail_url=thumbnail_url_abs,
        duration=video_duration,
        width=video_width,
        height=video_height,
        mime_type=video_mime,
        selection_source=source,
        schedule_id=schedule_id,
        expires_in_days=expires_in,
        selected_at=datetime.now(timezone.utc).isoformat(),
        video_revision=video_revision,
        video_size_bytes=video_size_bytes,
        video_checksum=video_revision,
    )
    response = ViewerManifestResponse(
        manifest_version=VIEWER_MANIFEST_VERSION,
        unique_id=unique_id,
        order_number=ar_order_number,
        marker_image_url=marker_image_url,
        photo_url=photo_url_abs,
        video=video_payload,
        expires_at=expires_at_str,
        status=ar_status,
        marker_revision=marker_revision,
        marker_size_bytes=marker_size_bytes,
        marker_checksum=marker_revision,
        next_change_at=next_change_at.isoformat() if next_change_at else None,
        offline_valid_until=offline_valid_until,
    )
    payload = response.model_dump(mode="json")

    # ── Cache in Redis ──────────────────────────────────────────────
    # A rotation advance changes the next response. Caching this one would
    # replay the old step and make sequential/cyclic rotation stall.
    rotates = source == "rotation" and getattr(video, "rotation_type", None) in ("sequential", "cyclic")
    if not rotates and not observe:
        await _set_cached_manifest(unique_id, payload)

    logger.info(
        "viewer_manifest_served",
        unique_id=unique_id,
        ar_content_id=ar_content_id,
        marker_image_url=marker_image_url,
        video_url=video_url_abs,
    )
    return JSONResponse(
        content=payload,
        headers=_manifest_headers(payload, "MISS"),
    )


async def _record_view(ar_content: ARContent, request: Request, db: AsyncSession) -> None:
    """Count a manifest request without inventing a unique visitor.

    Each manifest HTTP call used to create an ``ARViewSession`` with a fresh
    UUID, so ``unique_sessions`` was simply the number of API calls. Real
    sessions are created by the mobile client via ``/api/mobile/sessions``;
    here we only increment the content counter and record a distinct event.
    """
    try:
        ar_content.views_count = (ar_content.views_count or 0) + 1
        db.add(AnalyticsEvent(
            ar_content_id=ar_content.id,
            project_id=ar_content.project_id,
            company_id=ar_content.company_id,
            session_id=None,
            event_type="manifest_request",
            data={"source": "viewer_manifest"},
        ))
        await db.commit()
        await db.refresh(ar_content)
        logger.info(
            "viewer_manifest_views_incremented",
            ar_content_id=ar_content.id,
            views_count=ar_content.views_count,
        )
    except Exception as exc:
        logger.warning("failed_to_increment_views_manifest", error=str(exc))
        try:
            await db.rollback()
        except Exception:
            pass


def _parse_user_agent(ua_string: str) -> tuple[str, str, str]:
    """Return ``(device_type, browser_name, os_name)`` from a User-Agent string."""
    device_type = "unknown"
    browser_name = "unknown"
    os_name = "unknown"

    if not ua_string:
        return device_type, browser_name, os_name

    ua_lower = ua_string.lower()
    if "android" in ua_lower or "mobile" in ua_lower:
        device_type = "mobile"
    elif "ipad" in ua_lower or "tablet" in ua_lower:
        device_type = "tablet"
    elif "windows" in ua_lower or "macintosh" in ua_lower or "linux" in ua_lower:
        device_type = "desktop"

    if "android" in ua_lower:
        os_name = "Android"
    elif "iphone" in ua_lower or "ipad" in ua_lower:
        os_name = "iOS"
    elif "windows" in ua_lower:
        os_name = "Windows"
    elif "macintosh" in ua_lower or "mac os" in ua_lower:
        os_name = "macOS"
    elif "linux" in ua_lower:
        os_name = "Linux"

    if "vertexar" in ua_lower or "arcore" in ua_lower:
        browser_name = "V-Portal App"
    elif "chrome" in ua_lower and "safari" in ua_lower:
        browser_name = "Chrome"
    elif "firefox" in ua_lower:
        browser_name = "Firefox"
    elif "safari" in ua_lower:
        browser_name = "Safari"

    return device_type, browser_name, os_name
