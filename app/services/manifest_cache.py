"""Viewer manifest cache helpers.

The public Android client reads its playback manifest through `/api/viewer/...`.
That endpoint caches the assembled payload in Redis for a few seconds.  Any
admin mutation that changes the selected video, its availability or the marker
must drop the cached payload, otherwise visitors can keep seeing stale media
until the TTL expires.
"""

import json as _json
from datetime import datetime, timezone
from typing import Any

import structlog

from app.core.redis import redis_client

logger = structlog.get_logger(__name__)

MANIFEST_CACHE_TTL = 30
MANIFEST_CACHE_PREFIX = "manifest:"


def manifest_key(unique_id: str) -> str:
    return f"{MANIFEST_CACHE_PREFIX}{unique_id}"


async def get_manifest(unique_id: str) -> dict[str, Any] | None:
    """Return a cached manifest, or ``None`` on a miss or Redis outage."""
    try:
        raw = await redis_client.get(manifest_key(unique_id))
        if raw:
            payload = _json.loads(raw)
            for field in ("next_change_at", "offline_valid_until", "expires_at"):
                if payload.get(field):
                    boundary = datetime.fromisoformat(payload[field].replace("Z", "+00:00"))
                    if boundary.tzinfo is None:
                        boundary = boundary.replace(tzinfo=timezone.utc)
                    if boundary <= datetime.now(timezone.utc):
                        return None
            return payload
    except Exception:
        # Redis is optional for manifest reads; fall through to the database.
        pass
    return None


async def set_manifest(unique_id: str, payload: dict[str, Any]) -> None:
    """Cache a manifest for the short public-viewer TTL."""
    try:
        await redis_client.set(
            manifest_key(unique_id),
            _json.dumps(payload, default=str),
            ex=MANIFEST_CACHE_TTL,
        )
    except Exception:
        pass


async def invalidate_manifest(unique_id: str | None) -> None:
    """Drop a cached manifest after a playback-relevant mutation.

    Failures are deliberately swallowed: a stale cache entry expires on its
    own, while a failed admin save must not be rolled back because Redis is
    temporarily unavailable.
    """
    if not unique_id:
        return
    try:
        await redis_client.delete(manifest_key(str(unique_id)))
    except Exception as exc:
        logger.warning("manifest_cache_invalidation_failed", unique_id=str(unique_id), error=str(exc))


async def invalidate_manifest_for_content(db, content_id: int) -> None:
    """Resolve an AR content's public id and invalidate its manifest."""
    from sqlalchemy import select

    from app.models.ar_content import ARContent

    try:
        result = await db.execute(
            select(ARContent.unique_id).where(ARContent.id == content_id)
        )
        unique_id = result.scalar_one_or_none()
    except Exception as exc:
        logger.warning("manifest_cache_lookup_failed", content_id=content_id, error=str(exc))
        return
    await invalidate_manifest(unique_id)
