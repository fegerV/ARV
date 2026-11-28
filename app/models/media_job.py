"""Durable media-processing jobs.

FastAPI ``BackgroundTasks`` are lost if the process dies mid-thumbnail. Rows in
this table survive a restart and are retried on startup, so an interrupted
upload eventually gets its preview without re-uploading the file.
"""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class MediaJob(Base):
    __tablename__ = "media_jobs"

    __table_args__ = (
        Index("ix_media_jobs_status", "status", "created_at"),
        Index("ix_media_jobs_video_type", "video_id", "job_type"),
    )

    id = Column(Integer, primary_key=True)
    video_id = Column(Integer, ForeignKey("videos.id", ondelete="CASCADE"), nullable=False)
    ar_content_id = Column(Integer, ForeignKey("ar_content.id", ondelete="CASCADE"), nullable=True)
    job_type = Column(String(30), nullable=False, default="thumbnail")
    status = Column(String(20), nullable=False, default="pending")
    attempts = Column(Integer, nullable=False, default=0)
    last_error = Column(String(1000), nullable=True)
    created_at = Column(DateTime, default=_utcnow, nullable=False)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)
