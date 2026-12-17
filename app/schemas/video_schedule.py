from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, ConfigDict, Field, field_serializer


class VideoScheduleBase(BaseModel):
    start_time: datetime
    end_time: datetime
    description: str | None = Field(None, max_length=500)


class VideoScheduleCreate(VideoScheduleBase):
    video_id: int


class VideoScheduleUpdate(BaseModel):
    start_time: datetime | None = None
    end_time: datetime | None = None
    description: str | None = Field(None, max_length=500)


class VideoScheduleInDBBase(VideoScheduleBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    video_id: int
    status: str
    created_at: datetime
    updated_at: datetime


class VideoSchedule(VideoScheduleInDBBase):
    pass


class VideoSubscriptionUpdate(BaseModel):
    subscription: str  # Can be '1y', '2y', or ISO date string


class VideoRotationUpdate(BaseModel):
    rotation_type: str = Field(..., pattern="^(none|sequential|cyclic)$")


class VideoActiveUpdate(BaseModel):
    is_active: bool


class VideoPlaybackModeUpdate(BaseModel):
    mode: str = Field(..., pattern="^(manual|sequential|cyclic)$")
    active_video_id: int | None = None
    active_video_ids: list[int] | None = None


class VideoSetActiveResponse(BaseModel):
    status: str
    active_video_id: int
    message: str


class VideoStatusResponse(BaseModel):
    id: int
    title: str | None
    video_url: str | None
    preview_url: str | None
    is_active: bool
    rotation_type: str
    subscription_end: datetime | None
    status: str  # Computed: active, expiring, expired
    days_remaining: int | None  # Computed
    schedules_count: int  # Count of attached schedules
    schedules_summary: list[dict]  # Summary of schedule windows

    @field_serializer("video_url", "preview_url")
    def _serialize_media_url(self, value):
        from app.utils.signed_urls import sign_media_url

        return sign_media_url(value)