"""Recovery worker for media jobs interrupted by a restart or crash."""

from __future__ import annotations

import structlog
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.models.ar_content import ARContent
from app.models.media_job import MediaJob
from app.models.video import Video
from app.services.manifest_cache import invalidate_manifest
from app.services.thumbnail_service import thumbnail_service

logger = structlog.get_logger()

MAX_ATTEMPTS = 3


async def enqueue_thumbnail(
    db: AsyncSession,
    video_id: int,
    ar_content_id: int | None = None,
) -> MediaJob | None:
    """Queue one durable thumbnail job, deduplicating live jobs per video."""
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
    )
    db.add(job)
    await db.flush()
    return job


async def process_pending(db: AsyncSession, limit: int = 10) -> int:
    """Run at most ``limit`` pending/failed jobs, returning the processed count."""
    jobs = (await db.execute(
        select(MediaJob).where(
            or_(MediaJob.status == "pending", MediaJob.status == "failed"),
            MediaJob.attempts < MAX_ATTEMPTS,
        ).order_by(MediaJob.created_at.asc()).limit(limit)
    )).scalars().all()

    processed = 0
    for job in jobs:
        job.status = "processing"
        job.attempts += 1
        await db.commit()
        try:
            video = await db.get(Video, job.video_id)
            if video is None or not video.video_path:
                raise ValueError("video row or path is missing")

            result = await thumbnail_service.generate_video_thumbnail(
                video_path=video.video_path,
                company_id=(await db.get(ARContent, job.ar_content_id)).company_id
                if job.ar_content_id else None,
            )
            if result.get("status") != "ready":
                raise RuntimeError(str(result.get("error") or "thumbnail generation failed"))

            video.preview_url = result.get("thumbnail_url") or video.preview_url
            job.status = "done"
            job.last_error = None
            if job.ar_content_id:
                content = await db.get(ARContent, job.ar_content_id)
                if content:
                    await invalidate_manifest(getattr(content, "unique_id", None))
            logger.info("media_job_done", job_id=job.id, video_id=job.video_id)
        except Exception as exc:
            job.status = "failed"
            job.last_error = str(exc)[:1000]
            logger.warning("media_job_failed", job_id=job.id, error=str(exc))
        await db.commit()
        processed += 1
    return processed


async def recover_pending_media_jobs() -> int:
    """Startup entry point: drain jobs left behind by the previous process."""
    async with AsyncSessionLocal() as db:
        try:
            count = await process_pending(db)
            if count:
                logger.info("media_jobs_recovered", count=count)
            return count
        except Exception as exc:
            logger.warning("media_recovery_failed", error=str(exc))
            return 0
