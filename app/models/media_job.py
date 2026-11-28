"""Durable media-processing jobs.

FastAPI ``BackgroundTasks`` are lost if the process dies mid-thumbnail. Rows in
this table survive a restart, are claimed atomically with a lease, retried with
backoff and drained by a continuous worker, so an interrupted upload eventually
gets its preview without re-uploading the file.
"""

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class MediaJob(Base):
    __tablename__ = "media_jobs"

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processing', 'failed', 'done', 'dead')",
            name="ck_media_jobs_status",
        ),
        Index("ix_media_jobs_status", "status", "created_at"),
        Index("ix_media_jobs_video_type", "video_id", "job_type"),
        Index("ix_media_jobs_lease", "lease_until"),
        Index("ix_media_jobs_available", "status", "available_at", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    video_id = Column(Integer, ForeignKey("videos.id", ondelete="CASCADE"), nullable=False)
    ar_content_id = Column(Integer, ForeignKey("ar_content.id", ondelete="CASCADE"), nullable=True)
    job_type = Column(String(30), nullable=False, default="thumbnail")
    status = Column(String(20), nullable=False, default="pending")
    attempts = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=3)
    worker_id = Column(String(64), nullable=True)
    lease_until = Column(DateTime, nullable=True)
    heartbeat_at = Column(DateTime, nullable=True)
    available_at = Column(DateTime, nullable=True)
    last_error = Column(String(1000), nullable=True)
    created_at = Column(DateTime, default=_utcnow, nullable=False)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)
    completed_at = Column(DateTime, nullable=True)
