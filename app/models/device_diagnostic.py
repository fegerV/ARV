"""Privacy-preserving device compatibility diagnostics from V-Portal.

Only an app-generated random installation UUID is stored. No IMEI, serial,
Android ID, advertising IDs, contacts or camera images are collected.
"""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Index, Integer, String

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class DeviceDiagnostic(Base):
    __tablename__ = "device_diagnostics"

    __table_args__ = (
        Index("ix_device_diagnostics_event_type", "event_type", "created_at"),
        Index("ix_device_diagnostics_installation", "installation_id", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    event_id = Column(String(64), nullable=False, unique=True)
    installation_id = Column(String(64), nullable=False)
    event_type = Column(String(40), nullable=False, default="arcore_check")
    app_version = Column(String(32), nullable=True)
    version_code = Column(Integer, nullable=True)
    api_level = Column(Integer, nullable=True)
    android_version = Column(String(32), nullable=True)
    manufacturer = Column(String(64), nullable=True)
    device_model = Column(String(96), nullable=True)
    arcore_version = Column(String(32), nullable=True)
    arcore_check = Column(String(48), nullable=True)
    arcore_session_result = Column(String(48), nullable=True)
    created_at = Column(DateTime, default=_utcnow, nullable=False)
