"""Durable media-processing queue with atomic claims and lease recovery.

One handler (``process_job``) serves both the continuous worker and startup
recovery. The database is authoritative: a conditional UPDATE with a lease is
used for claiming, so several workers can run without processing a job twice.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import structlog
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.enums import VideoStatus
from app.models.ar_content import ARContent
from app.models.company import Company
from app.models.media_job import MediaJob
from app.models.video import Video
from app.services.manifest_cache import invalidate_manifest
from app.services.thumbnail_service import thumbnail_service

logger = structlog.get_logger()

LEASE_SECONDS = 120
BACKOFF_BASE_SECONDS = 5
MAX_BACKOFF_SECONDS = 300
_POLL_IDLE_SECONDS = 2.0
_MAX_JOBS_PER_BATCH = 200
_YADISK_PREFIX = "yadisk://"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def enqueue_thumbnail(
    db: AsyncSession,
    video_id: int,
    ar_content_id: int | None = None,
    *,
    force: bool = False,
) -> MediaJob | None:
    """Insert one thumbnail job, relying on a partial unique index for dedupe.

    ``force=True`` is idempotent while a live job exists: regeneration during
    an in-flight job must not raise or start a competing ffmpeg process.
    """
    existing = (await db.execute(
        select(MediaJob).where(
            MediaJob.video_id == video_id,
            MediaJob.job_type == "thumbnail",
            MediaJob.status.in_(("pending", "processing")),
        ).order_by(MediaJob.created_at.desc()).limit(1)
    )).scalar_one_or_none()
    if existing:
        return existing

    job = MediaJob(
        video_id=video_id,
        ar_content_id=ar_content_id,
        job_type="thumbnail",
        status="pending",
        attempts=0,
    )
    try:
        # Savepoint keeps an IntegrityError from rolling back the caller's
        # pending ARContent/Video inserts.
        async with db.begin_nested():
            db.add(job)
            await db.flush()
        return job
    except IntegrityError:
        # A concurrent enqueue may have won; reuse its job instead of failing
        # the caller's transaction (and leaving Video.status=PROCESSING).
        return (await db.execute(
            select(MediaJob).where(
                MediaJob.video_id == video_id,
                MediaJob.job_type == "thumbnail",
                MediaJob.status.in_(("pending", "processing")),
            ).order_by(MediaJob.created_at.desc()).limit(1)
        )).scalar_one_or_none()


async def requeue_expired(db: AsyncSession) -> int:
    """Reclaim expired leases; exhaust retries to a terminal dead state."""
    now = _utcnow()
    try:
        dead = await db.execute(
            update(MediaJob)
            .where(MediaJob.status == "processing")
            .where(or_(MediaJob.lease_until.is_(None), MediaJob.lease_until <= now))
            .where(MediaJob.attempts >= MediaJob.max_attempts)
            .values(
                status="dead", worker_id=None, lease_until=None,
                completed_at=now, last_error="attempts exhausted",
            )
        )
        result = await db.execute(
            update(MediaJob)
            .where(MediaJob.status == "processing")
            .where(or_(MediaJob.lease_until.is_(None), MediaJob.lease_until <= now))
            .where(MediaJob.attempts < MediaJob.max_attempts)
            .values(status="pending", worker_id=None, lease_until=None, heartbeat_at=None)
        )
        await db.commit()
        return (result.rowcount or 0) + (dead.rowcount or 0)
    except Exception:
        await db.rollback()
        raise


async def _claim(db: AsyncSession, job_id: int, worker_id: str) -> bool:
    """Atomically claim one job; rowcount==0 means another worker won."""
    now = _utcnow()
    result = await db.execute(
        update(MediaJob)
        .where(MediaJob.id == job_id)
        .where(MediaJob.status.in_(("pending", "failed")))
        .where(MediaJob.attempts < MediaJob.max_attempts)
        .where(or_(MediaJob.available_at.is_(None), MediaJob.available_at <= now))
        .where(or_(MediaJob.lease_until.is_(None), MediaJob.lease_until <= now))
        .values(
            status="processing",
            worker_id=worker_id,
            lease_until=now + timedelta(seconds=LEASE_SECONDS),
            heartbeat_at=now,
            attempts=MediaJob.attempts + 1,
        )
    )
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return (result.rowcount or 0) == 1


async def _resolve_local_video(db: AsyncSession, video: Video) -> tuple[str, str | None]:
    """Return a local path usable by ffmpeg plus an optional temp file to remove."""
    path = video.video_path or ""
    if not path.startswith(_YADISK_PREFIX):
        return path, None

    from app.core.storage_providers import get_provider_for_company
    from app.core.yandex_disk_provider import YandexDiskStorageProvider

    relative = path[len(_YADISK_PREFIX):]
    ar_content = await db.get(ARContent, video.ar_content_id) if video.ar_content_id else None
    company = await db.get(Company, ar_content.company_id) if ar_content and ar_content.company_id else None
    provider = await get_provider_for_company(company) if company else None
    if not isinstance(provider, YandexDiskStorageProvider):
        raise RuntimeError("No Yandex Disk provider for this video")

    handle = tempfile.NamedTemporaryFile(suffix=os.path.splitext(relative)[1] or ".mp4", delete=False)
    local_path = handle.name
    handle.close()
    try:
        if not await provider.get_file(relative, local_path):
            raise RuntimeError(f"Unable to download {relative} from Yandex Disk")
    except Exception:
        try:
            os.unlink(local_path)
        except OSError:
            pass
        raise
    return local_path, local_path


async def _heartbeat(job_id: int, worker_id: str) -> None:
    """Keep the lease alive during a long ffmpeg run; never renew a lost lease."""
    while True:
        await asyncio.sleep(LEASE_SECONDS / 3)
        try:
            async with AsyncSessionLocal() as db:
                await db.execute(
                    update(MediaJob)
                    .where(
                        MediaJob.id == job_id,
                        MediaJob.status == "processing",
                        MediaJob.worker_id == worker_id,
                    )
                    .values(
                        heartbeat_at=_utcnow(),
                        lease_until=_utcnow() + timedelta(seconds=LEASE_SECONDS),
                    )
                )
                await db.commit()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("media_job_heartbeat_failed", job_id=job_id, error=str(exc))


async def process_job(db: AsyncSession, job_id: int, worker_id: str) -> bool:
    """Canonical handler for a claimed job. Shared by worker and recovery."""
    job = await db.get(MediaJob, job_id)
    if job is None:
        return False
    if job.status != "processing" or job.worker_id != worker_id:
        logger.warning("media_job_not_owner", job_id=job_id, worker_id=worker_id)
        return False

    video_id = job.video_id
    ar_content_id = job.ar_content_id
    attempts = job.attempts
    max_attempts = job.max_attempts

    temp_path: str | None = None
    heartbeat: asyncio.Task | None = None
    expected_path: str | None = None
    preview_url: str | None = None
    thumbnail_path: str | None = None
    status = "failed"
    error: str | None = None

    try:
        video = await db.get(Video, video_id)
        if video is None:
            # Deleted while queued: terminal state, not a broken source.
            status, error = "dead", "video was deleted before processing"
        else:
            expected_path = video.video_path
            local_path, temp_path = await _resolve_local_video(db, video)
            if not local_path or not os.path.exists(local_path):
                raise FileNotFoundError(local_path or "video_path is empty")

            heartbeat = asyncio.create_task(_heartbeat(job_id, worker_id))
            result = await thumbnail_service.generate_video_thumbnail(
                local_path,
                thumbnail_name=f"video_{video_id}_thumb.webp",
            )
            if result.get("status") != "ready":
                raise RuntimeError(str(result.get("error") or "thumbnail generation failed"))
            preview_url = result.get("thumbnail_url")
            thumbnail_path = result.get("thumbnail_path")
            status = "done"
            logger.info("media_job_done", job_id=job_id, video_id=video_id)
    except Exception as exc:
        # A preview failure never marks the original video as broken.
        status = "failed" if attempts < max_attempts else "dead"
        error = str(exc)[:1000]
        logger.warning("media_job_failed", job_id=job_id, error=str(exc))
        try:
            await db.rollback()
        except Exception:
            pass
    finally:
        if heartbeat is not None:
            heartbeat.cancel()
            try:
                await asyncio.gather(heartbeat, return_exceptions=True)
            except Exception:
                pass
        if temp_path and os.path.exists(temp_path):
            try:
                os.unlink(temp_path)
            except OSError:
                pass

    now = _utcnow()
    values = {
        "status": status,
        "worker_id": None,
        "lease_until": None,
        "heartbeat_at": None,
        "last_error": error,
    }
    if status in ("done", "dead"):
        values["completed_at"] = now
    if status == "failed":
        values["available_at"] = now + timedelta(
            seconds=min(BACKOFF_BASE_SECONDS * (2 ** max(0, attempts - 1)), MAX_BACKOFF_SECONDS)
        )

    try:
        owned = await db.execute(
            update(MediaJob)
            .where(MediaJob.id == job_id, MediaJob.status == "processing", MediaJob.worker_id == worker_id)
            .values(**values)
        )
        await db.commit()
    except Exception:
        await db.rollback()
        return False
    if (owned.rowcount or 0) != 1:
        logger.warning("media_job_lost_lease", job_id=job_id)
        return False

    if status == "done" and preview_url is not None and expected_path is not None:
        try:
            updated = await db.execute(
                update(Video)
                .where(Video.id == video_id, Video.video_path == expected_path)
                .values(preview_url=preview_url, thumbnail_path=thumbnail_path, status=VideoStatus.READY)
            )
            await db.commit()
        except Exception:
            await db.rollback()
            return False
        if (updated.rowcount or 0) != 1:
            logger.warning("media_job_video_changed", job_id=job_id, video_id=video_id)
            return False  # deleted/replaced mid-flight: discard stale preview

    unique_id = None
    if ar_content_id:
        content = await db.get(ARContent, ar_content_id)
        unique_id = getattr(content, "unique_id", None)
    if status == "done" and unique_id:
        try:
            await invalidate_manifest(unique_id)
        except Exception as exc:
            logger.warning("media_manifest_invalidation_failed", error=str(exc))
    return status == "done"


async def process_pending(db: AsyncSession, worker_id: str, max_jobs: int = _MAX_JOBS_PER_BATCH) -> int:
    """Claim and process every currently available job (bounded per call)."""
    processed = 0
    while processed < max_jobs:
        now = _utcnow()
        candidates = (await db.execute(
            select(MediaJob.id).where(
                MediaJob.status.in_(("pending", "failed")),
                MediaJob.attempts < MediaJob.max_attempts,
                or_(MediaJob.available_at.is_(None), MediaJob.available_at <= now),
                or_(MediaJob.lease_until.is_(None), MediaJob.lease_until <= now),
            ).order_by(MediaJob.created_at.asc()).limit(max_jobs - processed)
        )).scalars().all()
        claimed = False
        for job_id in candidates:
            if not await _claim(db, job_id, worker_id):
                continue
            claimed = True
            await process_job(db, job_id, worker_id)
            processed += 1
        if not claimed:
            break
    return processed


async def recover_pending_media_jobs() -> int:
    """Startup pass: requeue stale leases and drain all available jobs."""
    async with AsyncSessionLocal() as db:
        try:
            await requeue_expired(db)
            count = await process_pending(db, f"recovery-{os.getpid()}-{uuid4().hex[:8]}")
            if count:
                logger.info("media_jobs_recovered", count=count)
            return count
        except Exception as exc:
            logger.warning("media_recovery_failed", error=str(exc))
            return 0


async def run_worker(stop_event: asyncio.Event, poll_interval: float = _POLL_IDLE_SECONDS) -> None:
    """Continuous worker: drains the queue and polls for newly enqueued jobs."""
    worker_id = f"worker-{os.getpid()}-{uuid4().hex[:8]}"
    async with AsyncSessionLocal() as db:
        while not stop_event.is_set():
            try:
                await requeue_expired(db)
                processed = await process_pending(db, worker_id)
            except Exception as exc:
                logger.warning("media_worker_cycle_failed", error=str(exc))
                processed = 0
            if processed == 0:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=poll_interval)
                except asyncio.TimeoutError:
                    pass
    logger.info("media_worker_stopped", worker_id=worker_id)
