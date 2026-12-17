"""Pydantic schemas for AR viewer API (manifest for Android ARCore app)."""

from typing import Optional

from pydantic import BaseModel, ConfigDict, field_serializer

from app.utils.signed_urls import sign_media_url


class ViewerManifestVideo(BaseModel):
    """Video object in viewer manifest."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    video_url: str
    thumbnail_url: str | None = None
    duration: int | None = None
    width: int | None = None
    height: int | None = None
    mime_type: str | None = None
    selection_source: str | None = None
    schedule_id: int | None = None
    expires_in_days: int | None = None
    selected_at: str | None = None
    # Optional fields for V-Portal 1.1.0 offline packages. Absent on older
    # payloads; old clients ignore them. Revisions, not URLs/IDs, are cache keys.
    video_revision: str | None = None
    video_size_bytes: int | None = None
    video_checksum: str | None = None

    @field_serializer("video_url", "thumbnail_url")
    def _serialize_media_url(self, value):
        return sign_media_url(value)


# Stable manifest version for client compatibility; bump when breaking changes are introduced.
VIEWER_MANIFEST_VERSION = "1"


class ViewerManifestResponse(BaseModel):
    """Response for GET /api/viewer/ar/{unique_id}/manifest."""

    manifest_version: str = VIEWER_MANIFEST_VERSION
    unique_id: str
    order_number: str
    marker_image_url: str
    photo_url: str
    video: ViewerManifestVideo
    expires_at: str
    status: str
    marker_revision: str | None = None
    marker_size_bytes: int | None = None
    marker_checksum: str | None = None
    next_change_at: str | None = None
    offline_valid_until: str | None = None

    @field_serializer("marker_image_url", "photo_url")
    def _serialize_media_url(self, value):
        return sign_media_url(value)
