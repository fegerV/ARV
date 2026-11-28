"""Distinct analytics events for the current and future V-Portal.

A single view session cannot express the difference between opening a QR code,
requesting a manifest, detecting a marker and actually playing a video. Keeping
events as rows makes those stages measurable without ever treating an API call
as a unique visitor.
"""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import JSON

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class AnalyticsEvent(Base):
    __tablename__ = "ar_analytics_events"

    __table_args__ = (
        Index("uq_analytics_events_event_id", "event_id", unique=True),
        Index("ix_ar_analytics_events_created_at", "created_at"),
        Index("ix_ar_analytics_events_content_type", "ar_content_id", "event_type"),
        Index("ix_ar_analytics_events_session_id", "session_id"),
    )

    id = Column(Integer, primary_key=True)
    ar_content_id = Column(Integer, ForeignKey("ar_content.id"), nullable=False)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=True)
    session_id = Column(String(36), nullable=True)
    event_id = Column(String(64), nullable=True)
    event_type = Column(String(40), nullable=False)
    # SQLite uses JSON, PostgreSQL the native JSONB type.
    data = Column(JSON().with_variant(JSONB, "postgresql"), nullable=True)
    created_at = Column(DateTime, default=_utcnow, nullable=False)
