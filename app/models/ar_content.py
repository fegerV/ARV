from sqlalchemy import Column, Integer, BigInteger, String, ForeignKey, Index, CheckConstraint, DateTime
from sqlalchemy import JSON, TypeDecorator
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import relationship
from app.core.database import Base
from app.enums import ArContentStatus
import re
import uuid
from datetime import datetime, timezone


def _utcnow() -> datetime:
    """Timezone-aware UTC now."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class UUIDString(TypeDecorator):
    """Stores UUID as string in Python; uses native UUID in PostgreSQL, String(36) in SQLite."""
    impl = String(36)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PG_UUID(as_uuid=True))
        return dialect.type_descriptor(String(36))

    def process_bind_param(self, value, dialect):
        if value is None:
            return value
        if dialect.name == "postgresql":
            return uuid.UUID(value) if isinstance(value, str) else value
        return str(value) if isinstance(value, uuid.UUID) else value

    def process_result_value(self, value, dialect):
        if value is None:
            return value
        return str(value)


class ARContent(Base):
    """AR Content model representing customer AR content with videos"""
    
    # Исправляем имя таблицы на то, которое используется в миграции
    __tablename__ = "ar_content"
    
    # Use Integer as primary key to match migration
    id = Column(Integer, primary_key=True)
    
    # Foreign Keys
    # project_id indexed via composite ix_ar_content_project_order
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    # company_id indexed via composite ix_ar_content_company_project
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    active_video_id = Column(Integer, ForeignKey("videos.id"), nullable=True)
    
    # Unique identifier for public links (UUID in PostgreSQL, string in SQLite; always str in Python)
    unique_id = Column(UUIDString, default=lambda: str(uuid.uuid4()), nullable=False, unique=True)
    
    # Order and customer information
    order_number = Column(String(50), nullable=False)
    # Client-supplied key: one AR object per (company, key) so a retried create
    # after a lost response returns the existing object instead of duplicating.
    creation_key = Column(String(64), nullable=True)
    customer_name = Column(String(255), nullable=True)
    customer_phone = Column(String(50), nullable=True)
    customer_email = Column(String(255), nullable=True)
    
    # Subscription and usage
    duration_years = Column(Integer, default=30, nullable=False)
    views_count = Column(Integer, default=0, nullable=False)
    
    # Video rotation state
    rotation_state = Column(Integer, default=0, nullable=True)  # Current index in rotation sequence
    
    # Status and metadata
    status = Column(String(50), default=ArContentStatus.PENDING, nullable=False)
    content_metadata = Column(JSON().with_variant(JSONB, "postgresql"), nullable=True)
    
    # File storage paths and URLs
    photo_path = Column(String(500), nullable=True)
    photo_url = Column(String(500), nullable=True)
    thumbnail_url = Column(String(500), nullable=True)  # Thumbnail URL for photo preview
    video_path = Column(String(500), nullable=True)
    video_url = Column(String(500), nullable=True)
    qr_code_path = Column(String(500), nullable=True)
    qr_code_url = Column(String(500), nullable=True)
    # AR marker fields
    marker_path = Column(String(500), nullable=True)
    marker_checksum = Column(String(64), nullable=True)
    marker_size_bytes = Column(BigInteger, nullable=True)
    marker_url = Column(String(500), nullable=True)
    marker_status = Column(String(50), default="pending", nullable=True)  # Status of marker generation
    marker_metadata = Column(JSON().with_variant(JSONB, "postgresql"), nullable=True)  # Additional marker metadata
    
    # Timestamps
    created_at = Column(DateTime, default=_utcnow, nullable=False)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)
    
    # Constraints and Indexes
    __table_args__ = (
        Index('ix_ar_content_project_order', 'project_id', 'order_number', unique=True),
        Index('ix_ar_content_company_project', 'company_id', 'project_id'),
        Index('ix_ar_content_created_at', 'created_at'),
        Index('ix_ar_content_status', 'status'),
        Index('ix_ar_content_active_video_id', 'active_video_id'),
        Index('uq_ar_content_company_creation_key', 'company_id', 'creation_key', unique=True),
        CheckConstraint('duration_years >= 1', name='check_duration_years'),
        CheckConstraint('views_count >= 0', name='check_views_count_non_negative'),
        CheckConstraint(
            "active_video_id IS NULL OR EXISTS (SELECT 1 FROM videos WHERE videos.id = ar_content.active_video_id AND videos.ar_content_id = ar_content.id)",
            name='ck_ar_content_active_video_belongs_to_content',
        ),
    )
    
    # Relationships
    project = relationship("Project", back_populates="ar_contents")
    company = relationship("Company", back_populates="ar_contents")
    videos = relationship("Video", back_populates="ar_content", cascade="all, delete-orphan", foreign_keys="Video.ar_content_id")
    active_video = relationship("Video", foreign_keys=[active_video_id])
    ai_jobs = relationship("AIJob", back_populates="ar_content", cascade="all, delete-orphan")
    
    @property
    def public_link(self) -> str:
        """Generate public link for AR viewer"""
        return f"/view/{self.unique_id}"
    
    @property
    def qr_code_path_property(self) -> str:
        """Generate QR code file path"""
        return f"/storage/qr/{self.id}.png"
    
    def validate_email(self):
        """Validate customer email if provided"""
        if self.customer_email:
            email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
            if not re.match(email_pattern, self.customer_email):
                raise ValueError("Invalid email format")
    
    def __repr__(self) -> str:
        return f"<ARContent id={self.id} order_number={self.order_number} status={self.status}>"
