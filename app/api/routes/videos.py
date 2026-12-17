from typing import List, Optional
import asyncio
from urllib.parse import quote
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, File, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select, and_, or_
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.core.database import get_db, AsyncSessionLocal
from app.models.video import Video
from app.models.ar_content import ARContent
from app.models.video_schedule import VideoSchedule as VideoScheduleModel
from app.models.video_rotation_schedule import VideoRotationSchedule
from app.models.user import User
from app.api.routes.auth import get_current_active_user
from app.api.deps_authz import require_permission
from app.services.manifest_cache import invalidate_manifest
from app.services.media_queue import enqueue_thumbnail
from app.schemas.video_schedule import (
    VideoScheduleCreate, VideoScheduleUpdate, VideoSchedule as VideoScheduleSchema,
    VideoSubscriptionUpdate, VideoRotationUpdate, VideoSetActiveResponse,
    VideoActiveUpdate, VideoPlaybackModeUpdate,
    VideoStatusResponse
)
from app.services.video_scheduler import (
    compute_video_status, compute_days_remaining,
)
from app.utils.ar_content import build_ar_content_storage_path, build_public_url
from app.utils.signed_urls import sign_media_url
from app.utils.video_utils import (
    validate_video_file, 
    get_video_metadata, 
    save_uploaded_video,
    generate_video_filename,
    transcode_video,
)
from app.services.thumbnail_service import ThumbnailService
from app.enums import VideoStatus


import os
import tempfile
import structlog

_log = structlog.get_logger()

# Mass-assignment protection: only these columns may be changed through the
# legacy PUT /videos/{id} endpoint. System fields (id, ar_content_id, storage
# paths, size, timestamps) are deliberately excluded so a caller cannot
# re-parent a video to another tenant's AR content.
_LEGACY_VIDEO_UPDATABLE_FIELDS = frozenset({
    "is_active",
    "rotation_type",
    "rotation_order",
    "rotation_weight",
    "is_default",
    "subscription_end",
})

_YADISK_PREFIX = "yadisk://"


def _video_upload_replay_payload(existing: Video, ar_content: ARContent) -> dict:
    """Response for a repeated Idempotency-Key upload (same shape as create)."""
    item = {name: getattr(existing, name) for name in (
        "id", "video_url", "video_path", "preview_url", "duration", "width", "height",
        "size_bytes", "mime_type", "status", "is_active", "rotation_type", "created_at", "updated_at",
    )}
    item.update(title=existing.filename, thumbnail_url=existing.preview_url)
    for field in ("video_url", "preview_url", "thumbnail_url"):
        item[field] = sign_media_url(item.get(field))
    return {
        "message": "Successfully uploaded 1 video(s)",
        "videos": [item],
        "ar_content": {"id": ar_content.id, "active_video_id": ar_content.active_video_id},
    }


def _utcnow_naive() -> datetime:
    """Return UTC now as naive datetime for DB/model consistency."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _is_yadisk_path(path: str) -> bool:
    """Проверяет, является ли путь ссылкой на Yandex Disk."""
    return path.startswith(_YADISK_PREFIX)


async def _download_yadisk_video(video_id: int, yadisk_path: str) -> str | None:
    """Скачивает видео с Yandex Disk во временный файл.

    Returns:
        Путь к временному файлу или None при ошибке.
    """
    log = _log.bind(video_id=video_id, yadisk_path=yadisk_path)

    from app.models.ar_content import ARContent
    from app.models.company import Company
    from app.core.storage_providers import get_provider_for_company
    from app.core.yandex_disk_provider import YandexDiskStorageProvider

    async with AsyncSessionLocal() as session:
        video = await session.get(Video, video_id)
        if not video:
            log.warning("yadisk_download_video_not_found")
            return None

        ar_content = await session.get(ARContent, video.ar_content_id)
        if not ar_content:
            log.warning("yadisk_download_ar_content_not_found")
            return None

        company = await session.get(Company, ar_content.company_id)
        if not company:
            log.warning("yadisk_download_company_not_found")
            return None

    provider = await get_provider_for_company(company)
    if not isinstance(provider, YandexDiskStorageProvider):
        log.warning("yadisk_download_wrong_provider")
        return None

    relative_path = yadisk_path[len(_YADISK_PREFIX):]

    suffix = os.path.splitext(relative_path)[1] or ".mp4"
    tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    tmp_path = tmp.name
    tmp.close()

    success = await provider.get_file(relative_path, tmp_path)
    if not success:
        log.error("yadisk_download_failed", relative_path=relative_path)
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        return None

    log.info("yadisk_download_success", tmp_path=tmp_path)
    return tmp_path


async def _generate_video_thumbnail_task(video_id: int, video_path: str) -> None:
    """Фоновая задача: генерация мультиразмерных WebP-превью для видео.

    Поддерживает как локальные пути, так и ``yadisk://`` ссылки.
    """
    log = _log.bind(video_id=video_id, video_path=video_path)
    log.info("video_thumbnail_task_started")

    local_path = video_path
    tmp_downloaded: str | None = None

    # Если видео на Yandex Disk — скачиваем во временный файл
    if _is_yadisk_path(video_path):
        tmp_downloaded = await _download_yadisk_video(video_id, video_path)
        if not tmp_downloaded:
            log.error("video_thumbnail_task_yadisk_download_failed")
            async with AsyncSessionLocal() as session:
                v = await session.get(Video, video_id)
                if v:
                    v.status = VideoStatus.FAILED
                    await session.commit()
            return
        local_path = tmp_downloaded

    try:
        svc = ThumbnailService()
        result = await svc.generate_video_thumbnail(
            local_path,
            thumbnail_name=f"video_{video_id}_thumb.webp",
        )
    finally:
        # Удаляем временный файл если скачивали с YD
        if tmp_downloaded and os.path.exists(tmp_downloaded):
            os.remove(tmp_downloaded)
            log.info("yadisk_temp_file_cleaned", tmp_path=tmp_downloaded)

    if result.get("status") != "ready":
        log.warning(
            "video_thumbnail_task_failed",
            error=result.get("error", "unknown"),
        )
        async with AsyncSessionLocal() as session:
            v = await session.get(Video, video_id)
            if v:
                v.status = VideoStatus.FAILED
                await session.commit()
        return

    async with AsyncSessionLocal() as session:
        v = await session.get(Video, video_id)
        if not v:
            log.warning("video_thumbnail_task_video_not_found")
            return
        v.thumbnail_path = result.get("thumbnail_path")
        v.preview_url = result.get("thumbnail_url")
        v.status = VideoStatus.READY
        await session.commit()

    log.info(
        "video_thumbnail_task_completed",
        thumbnail_url=result.get("thumbnail_url"),
        sizes=list(result.get("thumbnails", {}).keys()),
    )

router = APIRouter()


@router.post("/validate")
async def validate_video(
    video_file: UploadFile = File(...),
    current_user: User = Depends(require_permission("video.manage")),
) -> dict:
    """Inspect a video before upload without persisting anything.

    The creation form uses this to surface codec/resolution/duration problems
    while the administrator is still choosing files, rather than after the AR
    object has already been written.
    """
    validate_video_file(video_file)
    suffix = Path(video_file.filename or "").suffix.lower() or ".mp4"
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp_path = tmp.name
            while chunk := await video_file.read(1024 * 1024):
                tmp.write(chunk)
        metadata = await get_video_metadata(tmp_path)
    except HTTPException:
        raise
    except Exception as exc:
        _log.warning("video_preupload_validation_failed", error=str(exc))
        raise HTTPException(status_code=422, detail="Invalid video file") from exc
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    warnings: list[str] = []
    if not metadata.get("duration"):
        warnings.append("Не удалось определить длительность видео")
    width = metadata.get("width") or 0
    height = metadata.get("height") or 0
    if width and height and (width < 640 or height < 360):
        warnings.append(f"Низкое разрешение {width}×{height}; рекомендуется не ниже 640×360")
    fps = metadata.get("fps") or 0
    if 0 < fps < 15:
        warnings.append(f"Низкая частота кадров: {fps:.1f} fps")
    if metadata.get("codec") in (None, "", "unknown"):
        warnings.append("Не удалось определить кодек; проверьте файл перед публикацией")

    return {
        "valid": True,
        "filename": video_file.filename,
        "size_bytes": metadata.get("size_bytes"),
        "metadata": metadata,
        "warnings": warnings,
    }


@router.post("/{video_id}/regenerate-thumbnail")
async def regenerate_video_thumbnail(
    request: Request,
    video_id: int,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("video.manage")),
) -> dict:
    """Перегенерация WebP-превью для существующего видео.

    Запускает фоновую задачу генерации мультиразмерных превью.
    Возвращает статус немедленно — результат будет доступен после обработки.
    """
    video = await db.get(Video, video_id)
    if not video:
        raise HTTPException(status_code=404, detail="Video not found")

    ar_content = await db.get(ARContent, video.ar_content_id)
    if not getattr(current_user, 'is_super_admin', False):
        if ar_content is None or ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this video")

    if not video.video_path:
        raise HTTPException(
            status_code=400,
            detail="Video file path is missing, cannot generate thumbnail",
        )

    video.status = VideoStatus.PROCESSING
    await db.commit()
    await invalidate_manifest(getattr(ar_content, "unique_id", None) if ar_content else None)

    await enqueue_thumbnail(db, video.id, video.ar_content_id, force=True)
    await db.commit()

    _log.info("video_thumbnail_regeneration_requested", video_id=video_id)
    return {"status": "processing", "video_id": video_id}


def parse_subscription_preset(preset: str) -> datetime:
    """Parse subscription preset like '1y', '2y' to datetime."""
    if preset == '1y':
        return _utcnow_naive() + timedelta(days=365)
    elif preset == '2y':
        return _utcnow_naive() + timedelta(days=730)
    else:
        # Try to parse as ISO date
        try:
            parsed = datetime.fromisoformat(preset.replace('Z', '+00:00'))
            if parsed.tzinfo is not None:
                return parsed.astimezone(timezone.utc).replace(tzinfo=None)
            return parsed
        except ValueError:
            raise ValueError(f"Invalid subscription format: {preset}")


@router.post("/ar-content/{content_id}/videos")
async def upload_videos(
    request: Request,
    content_id: str,
    videos: list[UploadFile] = File(...),
    background_tasks: BackgroundTasks = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("video.manage")),
):
    """Upload one or multiple videos for AR content.

    Supports both local and Yandex Disk storage providers.  For YD the
    video is saved to a temp file, metadata extracted with ffprobe, then
    uploaded to Yandex Disk.  A thumbnail generation background task is
    always enqueued.
    """
    log = _log.bind(content_id=content_id)

    try:
        content_uuid = int(content_id)
        log.info("video_upload_started", videos_count=len(videos))
    except (TypeError, ValueError):
        log.error("invalid_content_id")
        raise HTTPException(status_code=400, detail="content_id must be int")

    # Verify AR content exists and load relations eagerly
    from sqlalchemy.orm import selectinload

    stmt_content = (
        select(ARContent)
        .options(
            selectinload(ARContent.company),
            selectinload(ARContent.project),
        )
        .where(ARContent.id == content_uuid)
        .with_for_update()
    )
    result_content = await db.execute(stmt_content)
    ar_content = result_content.scalar_one_or_none()
    if not ar_content:
        raise HTTPException(status_code=404, detail="AR content not found")

    if not getattr(current_user, 'is_super_admin', False):
        if ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")

    # Resolve storage provider for the company
    upload_key = request.headers.get("Idempotency-Key")
    if upload_key:
        import re
        if len(videos) != 1 or not re.fullmatch(r"[a-zA-Z0-9_-]{16,64}", upload_key):
            raise HTTPException(status_code=400, detail="Idempotency-Key requires one file and 16-64 safe characters")
        existing = (await db.execute(select(Video).where(
            Video.ar_content_id == content_uuid, Video.upload_key == upload_key,
        ))).scalar_one_or_none()
        if existing:
            return _video_upload_replay_payload(existing, ar_content)

    from app.core.storage_providers import get_provider_for_company
    from app.core.yandex_disk_provider import YandexDiskStorageProvider

    provider = await get_provider_for_company(ar_content.company)
    is_yd = isinstance(provider, YandexDiskStorageProvider)

    # Build YD relative prefix (same structure used during AR content creation)
    yd_relative_prefix: str | None = None
    if is_yd:
        from app.utils.slug_utils import generate_slug
        from app.utils.ar_content import sanitize_filename

        project_slug = (
            generate_slug(ar_content.project.name)
            if ar_content.project
            else f"Project_{ar_content.project_id}"
        )
        order_folder = sanitize_filename(ar_content.order_number, max_length=50)
        yd_relative_prefix = f"{project_slug}/{order_folder}"

    # Check if this AR content already has an active video
    # is_first_video is determined inside the loop after flush to avoid
    # race conditions when multiple videos are uploaded concurrently.
    check_first_video = ar_content.active_video_id is None

    # Build local storage paths (used for metadata extraction & local storage)
    storage_base_path = build_ar_content_storage_path(
        company_id=ar_content.company_id,
        project_id=ar_content.project_id,
        order_number=ar_content.order_number,
        company_name=ar_content.company.name if ar_content.company else None,
        project_name=ar_content.project.name if ar_content.project else None,
    )
    videos_storage_path = storage_base_path / "videos"

    created_videos = []

    for upload_file in videos:
        validate_video_file(upload_file)

        # Calculate subscription_end based on AR content duration_years
        subscription_end = None
        if ar_content.duration_years:
            subscription_end = _utcnow_naive() + timedelta(
                days=365 * ar_content.duration_years,
            )

        # Create video record first to get ID
        video = Video(
            ar_content_id=content_uuid,
            upload_key=upload_key,
            filename=upload_file.filename,
            status=VideoStatus.PROCESSING,
            rotation_type="none",
            is_active=False,
            subscription_end=subscription_end,
        )

        try:
            db.add(video)
            await db.flush()  # Get the video ID without committing
            # Durable fallback: if the process dies before its BackgroundTask runs,
            # startup recovery will still generate the preview.
            await enqueue_thumbnail(db, video.id, content_uuid)

            filename = generate_video_filename(upload_file.filename, video.id)
            local_video_path = videos_storage_path / filename

            # Always save locally first — ffprobe needs a local file
            await save_uploaded_video(upload_file, local_video_path)

            # Transcode to standardized H.264/AAC MP4 for consistent playback
            transcoded_path = videos_storage_path / f"transcoded_{video.id}.mp4"
            try:
                await transcode_video(str(local_video_path), str(transcoded_path))
                if transcoded_path.exists():
                    os.replace(transcoded_path, local_video_path)
            except Exception as exc:
                log.warning("video_transcode_skipped", video_id=video.id, error=str(exc))
                if transcoded_path.exists():
                    os.remove(transcoded_path)

            # Extract metadata from the local file
            metadata = await get_video_metadata(str(local_video_path))
            from app.services.media_identity import fingerprint
            checksum, media_size = await asyncio.to_thread(fingerprint, local_video_path)

            if is_yd:
                # Upload to Yandex Disk
                yd_dest = f"{yd_relative_prefix}/videos/{filename}"
                yd_ref = await provider.save_file(
                    str(local_video_path), yd_dest,
                )
                # Store signed proxy URL directly so v-portal app can play video without yadisk:// scheme
                relative_path = yd_ref.replace("yadisk://", "", 1) if yd_ref else yd_dest
                from app.utils.signed_urls import build_yd_file_url

                db_video_url = build_yd_file_url(relative_path, ar_content.company_id)
                db_video_path = yd_ref or provider.get_public_url(yd_dest)
                log.info(
                    "video_uploaded_to_yd",
                    video_id=video.id,
                    yd_dest=yd_dest,
                    proxy_url=db_video_url,
                )
            else:
                db_video_path = str(local_video_path)
                db_video_url = build_public_url(local_video_path)

            # Update video record
            video.video_path = db_video_path
            video.video_url = db_video_url
            # The thumbnail job owns preview_url; a video file is not an image.
            video.duration = (
                int(metadata["duration"])
                if metadata.get("duration") is not None
                else None
            )
            video.width = metadata.get("width")
            video.height = metadata.get("height")
            video.size_bytes = media_size
            video.checksum = checksum
            video.mime_type = metadata.get("mime_type")

            # If this is the first video, mark it as active.
            # Re-check active_video_id after flush to avoid race conditions.
            if check_first_video and len(created_videos) == 0:
                await db.refresh(ar_content)
                if ar_content.active_video_id is None:
                    video.is_active = True
                    ar_content.active_video_id = video.id

            await db.commit()
            await invalidate_manifest(getattr(ar_content, "unique_id", None))
            await db.refresh(video)

            # The durable MediaJob created above is the single source of
            # preview work; the continuous worker handles local and YD files.
            # No BackgroundTask here: it used to race the queue.

            created_videos.append({
                "id": video.id,
                "title": video.filename,
                "video_url": sign_media_url(video.video_url),
                "video_path": video.video_path,
                "thumbnail_url": sign_media_url(video.preview_url),
                "preview_url": sign_media_url(video.preview_url),
                "duration": video.duration,
                "width": video.width,
                "height": video.height,
                "size_bytes": video.size_bytes,
                "mime_type": video.mime_type,
                "status": video.status,
                "is_active": video.is_active,
                "rotation_type": video.rotation_type,
                "created_at": video.created_at,
                "updated_at": video.updated_at,
            })

        except Exception as exc:
            await db.rollback()
            # A concurrent retry with the same Idempotency-Key may have won
            # the unique (ar_content_id, upload_key) race: replay its video
            # instead of reporting a failure for a committed upload.
            if upload_key:
                existing = (await db.execute(select(Video).where(
                    Video.ar_content_id == content_uuid, Video.upload_key == upload_key,
                ))).scalar_one_or_none()
                if existing is not None:
                    refreshed = await db.get(ARContent, content_uuid)
                    if refreshed is not None:
                        log.info("video_upload_replayed_after_race", video_id=existing.id)
                        return _video_upload_replay_payload(existing, refreshed)
            log.error(
                "video_upload_failed",
                filename=upload_file.filename,
                error=str(exc),
                exc_info=True,
            )
            raise HTTPException(
                status_code=500,
                detail="Failed to process video",
            )

    log.info("video_upload_completed", videos_count=len(created_videos))
    return {
        "message": f"Successfully uploaded {len(created_videos)} video(s)",
        "videos": created_videos,
        "ar_content": {
            "id": ar_content.id,
            "active_video_id": ar_content.active_video_id,
        },
    }


@router.get("/ar-content/{content_id}/videos", response_model=list[VideoStatusResponse])
async def list_videos(
    request: Request,
    content_id: str,
    db: AsyncSession = Depends(get_db),
    include_schedules: bool = Query(False, description="Include full schedule details"),
    current_user: User = Depends(get_current_active_user),
):
    """Get all videos for AR content with computed status and schedule info."""
    try:
        content_uuid = int(content_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="content_id must be int")

    # Verify AR content exists
    ar_content = await db.get(ARContent, content_uuid)
    if not ar_content:
        raise HTTPException(status_code=404, detail="AR content not found")

    if not getattr(current_user, 'is_super_admin', False):
        if ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")

    # Get all videos for this AR content
    stmt = select(Video).where(Video.ar_content_id == content_uuid).order_by(Video.rotation_order.asc(), Video.id.asc())
    result = await db.execute(stmt)
    videos = result.scalars().all()
    
    # Batch load all schedules for all videos (avoid N+1)
    video_ids = [v.id for v in videos]
    schedule_map: dict[int, list] = {}
    if video_ids:
        schedules_stmt = select(VideoScheduleModel).where(VideoScheduleModel.video_id.in_(video_ids))
        schedules_result = await db.execute(schedules_stmt)
        all_schedules = schedules_result.scalars().all()
        for schedule in all_schedules:
            schedule_map.setdefault(schedule.video_id, []).append(schedule)

    video_responses = []
    now = _utcnow_naive()
    for video in videos:
        schedules = schedule_map.get(video.id, [])
        
        # Compute status and days remaining
        status = compute_video_status(video, now)
        days_remaining = compute_days_remaining(video, now)
        
        # Build schedules summary
        schedules_summary = []
        for schedule in schedules:
            schedules_summary.append({
                "id": schedule.id,
                "start_time": schedule.start_time,
                "end_time": schedule.end_time,
                "status": schedule.status,
                "description": schedule.description
            })
        
        video_responses.append({
            "id": video.id,
            "title": video.filename,
            "video_url": sign_media_url(video.video_url),
            "preview_url": sign_media_url(video.preview_url),
            "is_active": video.is_active,
            "rotation_type": video.rotation_type,
            "subscription_end": video.subscription_end,
            "status": status,
            "days_remaining": days_remaining,
            "schedules_count": len(schedules),
            "schedules_summary": schedules_summary if include_schedules else []
        })
    
    return video_responses


@router.patch("/ar-content/{content_id}/videos/{video_id}/set-active", response_model=VideoSetActiveResponse)
async def set_video_active(
    request: Request,
    content_id: str,
    video_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("video.manage")),
):
    """Atomically set a video as the active one for AR content."""
    try:
        content_uuid = int(content_id)
        video_uuid = int(video_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="content_id and video_id must be int")

    # Verify AR content exists
    ar_content = await db.get(ARContent, content_uuid)
    if not ar_content:
        raise HTTPException(status_code=404, detail="AR content not found")
    
    if not getattr(current_user, 'is_super_admin', False):
        if ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")
    
    # Verify video exists and belongs to this AR content
    video = await db.get(Video, video_uuid)
    if not video or video.ar_content_id != content_uuid:
        raise HTTPException(status_code=404, detail="Video not found or doesn't belong to this AR content")
    
    try:
        # Clear is_active flag for all other videos in this AR content
        stmt_clear = (
            Video.__table__
            .update()
            .where(Video.ar_content_id == content_uuid)
            .values(is_active=False)
        )
        await db.execute(stmt_clear)
        
        # Set the target video as active
        video.is_active = True
        ar_content.active_video_id = video_uuid
        ar_content.rotation_state = 0  # Reset rotation state
        
        await db.commit()
        await invalidate_manifest(getattr(ar_content, "unique_id", None))
        
        return VideoSetActiveResponse(
            status="success",
            active_video_id=video_uuid,
            message=f"Video {video_uuid} is now the active video for AR content {content_uuid}"
        )
        
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to set active video")


@router.patch("/ar-content/{content_id}/videos/{video_id}/subscription")
async def update_video_subscription(
    request: Request,
    content_id: str,
    video_id: str,
    subscription_data: VideoSubscriptionUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("video.manage")),
):
    """Update video subscription end date."""
    try:
        content_uuid = int(content_id)
        video_uuid = int(video_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="content_id and video_id must be int")

    # Verify AR content exists
    ar_content = await db.get(ARContent, content_uuid)
    if not ar_content:
        raise HTTPException(status_code=404, detail="AR content not found")

    if not getattr(current_user, 'is_super_admin', False):
        if ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")

    # Verify video exists and belongs to this AR content
    video = await db.get(Video, video_uuid)
    if not video or video.ar_content_id != content_uuid:
        raise HTTPException(status_code=404, detail="Video not found or doesn't belong to this AR content")
    
    try:
        # Parse subscription date
        subscription_end = parse_subscription_preset(subscription_data.subscription)
        
        # Update subscription
        video.subscription_end = subscription_end
        
        # If subscription is already in the past, deactivate video
        if subscription_end <= _utcnow_naive():
            video.is_active = False
            # If this was the active video, clear it
            if ar_content.active_video_id == video_uuid:
                ar_content.active_video_id = None
        
        await db.commit()
        await invalidate_manifest(getattr(ar_content, "unique_id", None))
        
        return {
            "status": "updated",
            "subscription_end": subscription_end,
            "is_active": video.is_active,
            "message": f"Subscription updated for video {video_uuid}"
        }
        
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to update subscription")


@router.patch("/ar-content/{content_id}/videos/{video_id}/rotation")
async def update_video_rotation(
    request: Request,
    content_id: str,
    video_id: str,
    rotation_data: VideoRotationUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("video.manage")),
):
    """Update video rotation type and reset rotation state."""
    try:
        content_uuid = int(content_id)
        video_uuid = int(video_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="content_id and video_id must be int")

    # Verify AR content exists
    ar_content = await db.get(ARContent, content_uuid)
    if not ar_content:
        raise HTTPException(status_code=404, detail="AR content not found")
    
    if not getattr(current_user, 'is_super_admin', False):
        if ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")
    
    # Verify video exists and belongs to this AR content
    video = await db.get(Video, video_uuid)
    if not video or video.ar_content_id != content_uuid:
        raise HTTPException(status_code=404, detail="Video not found or doesn't belong to this AR content")
    
    try:
        # Validate rotation type
        valid_types = ["none", "sequential", "cyclic"]
        if rotation_data.rotation_type not in valid_types:
            raise HTTPException(
                status_code=400, 
                detail=f"Invalid rotation type. Must be one of: {', '.join(valid_types)}"
            )
        
        # Update rotation type
        video.rotation_type = rotation_data.rotation_type
        
        # Reset rotation state for the AR content so viewer starts at index 0
        if rotation_data.rotation_type != "none":
            ar_content.rotation_state = 0
        
        await db.commit()
        await invalidate_manifest(getattr(ar_content, "unique_id", None))
        
        return {
            "status": "updated",
            "rotation_type": rotation_data.rotation_type,
            "rotation_state": ar_content.rotation_state,
            "message": f"Rotation type updated to '{rotation_data.rotation_type}' for video {video_uuid}"
        }
        
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to update rotation")


@router.patch("/ar-content/{content_id}/videos/{video_id}/active")
async def update_video_active_flag(
    request: Request,
    content_id: str,
    video_id: str,
    active_data: VideoActiveUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("video.manage")),
):
    """Toggle video active flag for rotation/scheduling."""
    import structlog
    log = structlog.get_logger()

    try:
        content_uuid = int(content_id)
        video_uuid = int(video_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="content_id and video_id must be int")

    ar_content = await db.get(ARContent, content_uuid)
    if not ar_content:
        raise HTTPException(status_code=404, detail="AR content not found")

    if not getattr(current_user, 'is_super_admin', False):
        if ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")

    video = await db.get(Video, video_uuid)
    if not video or video.ar_content_id != content_uuid:
        raise HTTPException(status_code=404, detail="Video not found or doesn't belong to this AR content")

    try:
        video.is_active = bool(active_data.is_active)
        if not video.is_active and ar_content.active_video_id == video_uuid:
            ar_content.active_video_id = None

        await db.commit()
        await invalidate_manifest(getattr(ar_content, "unique_id", None))
        await db.refresh(video)

        return {
            "status": "updated",
            "video_id": video.id,
            "is_active": video.is_active
        }
    except Exception as exc:
        await db.rollback()
        log.error("update_video_active_failed", error=str(exc), content_id=content_id, video_id=video_id)
        raise HTTPException(status_code=500, detail="Failed to update video active flag")


@router.patch("/ar-content/{content_id}/playback-mode")
async def update_playback_mode(
    request: Request,
    content_id: str,
    mode_data: VideoPlaybackModeUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("video.manage")),
):
    """Switch playback mode between manual and automatic rotation."""
    import structlog
    log = structlog.get_logger()

    try:
        content_uuid = int(content_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="content_id must be int")

    ar_content = await db.get(ARContent, content_uuid)
    if not ar_content:
        raise HTTPException(status_code=404, detail="AR content not found")

    if not getattr(current_user, 'is_super_admin', False):
        if ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")

    stmt = select(Video).where(Video.ar_content_id == content_uuid).order_by(Video.id.asc())
    result = await db.execute(stmt)
    videos = list(result.scalars().all())
    if not videos:
        raise HTTPException(status_code=400, detail="No videos found for this AR content")

    try:
        if mode_data.mode == "manual":
            if not mode_data.active_video_id:
                raise HTTPException(status_code=400, detail="active_video_id is required for manual mode")

            target = next((v for v in videos if v.id == mode_data.active_video_id), None)
            if not target:
                raise HTTPException(status_code=404, detail="Active video not found for this AR content")

            for v in videos:
                v.is_active = (v.id == target.id)
                v.rotation_type = "none"

            ar_content.active_video_id = target.id
            ar_content.rotation_state = 0
        else:
            active_ids = mode_data.active_video_ids or []
            if not active_ids:
                raise HTTPException(status_code=400, detail="active_video_ids is required for automatic mode")

            active_set = set(active_ids)
            unknown_ids = [vid for vid in active_ids if not any(v.id == vid for v in videos)]
            if unknown_ids:
                raise HTTPException(status_code=404, detail=f"Unknown video IDs: {unknown_ids}")

            for v in videos:
                v.is_active = v.id in active_set
                v.rotation_type = mode_data.mode

            ar_content.active_video_id = None
            ar_content.rotation_state = 0

        await db.commit()
        await invalidate_manifest(getattr(ar_content, "unique_id", None))

        return {
            "status": "updated",
            "mode": mode_data.mode,
            "active_video_id": ar_content.active_video_id,
            "active_video_ids": [v.id for v in videos if v.is_active]
        }
    except HTTPException:
        raise
    except Exception as exc:
        await db.rollback()
        log.error("update_playback_mode_failed", error=str(exc), content_id=content_id)
        raise HTTPException(status_code=500, detail="Failed to update playback mode")


# Schedule CRUD endpoints
@router.get("/ar-content/{content_id}/videos/{video_id}/schedules", response_model=list[VideoScheduleSchema])
async def list_video_schedules(
    request: Request,
    content_id: str,
    video_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Get all schedules for a video."""
    try:
        content_uuid = int(content_id)
        video_uuid = int(video_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="content_id and video_id must be int")

    # Verify video exists and belongs to this AR content
    video = await db.get(Video, video_uuid)
    if not video or video.ar_content_id != content_uuid:
        raise HTTPException(status_code=404, detail="Video not found or doesn't belong to this AR content")

    ar_content = await db.get(ARContent, content_uuid)
    if not getattr(current_user, 'is_super_admin', False):
        if ar_content is None or ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")

    stmt = select(VideoScheduleModel).where(VideoScheduleModel.video_id == video_uuid).order_by(VideoScheduleModel.start_time.asc())
    result = await db.execute(stmt)
    schedules = result.scalars().all()
    
    return schedules


@router.post("/ar-content/{content_id}/videos/{video_id}/schedules", response_model=VideoScheduleSchema)
async def create_video_schedule(
    request: Request,
    content_id: str,
    video_id: str,
    schedule_data: VideoScheduleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("schedule.manage")),
):
    """Create a new schedule for a video."""
    try:
        content_uuid = int(content_id)
        video_uuid = int(video_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="content_id and video_id must be int")

    # Verify video exists and belongs to this AR content
    video = await db.get(Video, video_uuid)
    if not video or video.ar_content_id != content_uuid:
        raise HTTPException(status_code=404, detail="Video not found or doesn't belong to this AR content")

    ar_content = await db.get(ARContent, content_uuid)
    if not getattr(current_user, 'is_super_admin', False):
        if ar_content is None or ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")

    # Validate time range
    if schedule_data.start_time >= schedule_data.end_time:
        raise HTTPException(status_code=400, detail="Start time must be before end time")
    
    try:
        # Check for overlapping schedules
        overlap_stmt = select(VideoScheduleModel).where(
            and_(
                VideoScheduleModel.video_id == video_uuid,
                or_(
                    # New schedule starts during existing schedule
                    and_(
                        VideoScheduleModel.start_time <= schedule_data.start_time,
                        VideoScheduleModel.end_time > schedule_data.start_time
                    ),
                    # New schedule ends during existing schedule
                    and_(
                        VideoScheduleModel.start_time < schedule_data.end_time,
                        VideoScheduleModel.end_time >= schedule_data.end_time
                    ),
                    # New schedule completely contains existing schedule
                    and_(
                        VideoScheduleModel.start_time >= schedule_data.start_time,
                        VideoScheduleModel.end_time <= schedule_data.end_time
                    )
                )
            )
        )
        
        existing_schedules = await db.execute(overlap_stmt)
        if existing_schedules.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="Schedule overlaps with existing schedule")
        
        # Create new schedule
        schedule = VideoScheduleModel(
            video_id=video_uuid,
            start_time=schedule_data.start_time,
            end_time=schedule_data.end_time,
            description=schedule_data.description,
        )
        
        db.add(schedule)
        await db.commit()
        await invalidate_manifest(getattr(ar_content, "unique_id", None))
        await db.refresh(schedule)
        
        return schedule
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to create schedule")


@router.patch("/ar-content/{content_id}/videos/{video_id}/schedules/{schedule_id}", response_model=VideoScheduleSchema)
async def update_video_schedule(
    request: Request,
    content_id: str,
    video_id: str,
    schedule_id: str,
    schedule_data: VideoScheduleUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("schedule.manage")),
):
    """Update an existing schedule."""
    try:
        content_uuid = int(content_id)
        video_uuid = int(video_id)
        schedule_uuid = int(schedule_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="content_id, video_id, schedule_id must be int")

    # Verify video exists and belongs to this AR content
    video = await db.get(Video, video_uuid)
    if not video or video.ar_content_id != content_uuid:
        raise HTTPException(status_code=404, detail="Video not found or doesn't belong to this AR content")
    
    ar_content = await db.get(ARContent, content_uuid)
    if not getattr(current_user, 'is_super_admin', False):
        if ar_content is None or ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")
    
    # Get existing schedule
    schedule = await db.get(VideoScheduleModel, schedule_uuid)
    if not schedule or schedule.video_id != video_uuid:
        raise HTTPException(status_code=404, detail="Schedule not found")
    
    try:
        # Update fields if provided
        if schedule_data.start_time is not None:
            schedule.start_time = schedule_data.start_time
        if schedule_data.end_time is not None:
            schedule.end_time = schedule_data.end_time
        if schedule_data.description is not None:
            schedule.description = schedule_data.description
        
        # Validate time range
        if schedule.start_time >= schedule.end_time:
            raise HTTPException(status_code=400, detail="Start time must be before end time")
        
        # Check for overlapping schedules (excluding this one)
        overlap_stmt = select(VideoScheduleModel).where(
            and_(
                VideoScheduleModel.video_id == video_uuid,
                VideoScheduleModel.id != schedule_uuid,
                or_(
                    # Updated schedule starts during existing schedule
                    and_(
                        VideoScheduleModel.start_time <= schedule.start_time,
                        VideoScheduleModel.end_time > schedule.start_time
                    ),
                    # Updated schedule ends during existing schedule
                    and_(
                        VideoScheduleModel.start_time < schedule.end_time,
                        VideoScheduleModel.end_time >= schedule.end_time
                    ),
                    # Updated schedule completely contains existing schedule
                    and_(
                        VideoScheduleModel.start_time >= schedule.start_time,
                        VideoScheduleModel.end_time <= schedule.end_time
                    )
                )
            )
        )
        
        existing_schedules = await db.execute(overlap_stmt)
        if existing_schedules.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="Schedule overlaps with existing schedule")
        
        await db.commit()
        await invalidate_manifest(getattr(ar_content, "unique_id", None))
        await db.refresh(schedule)
        
        return schedule
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to update schedule")


@router.delete("/ar-content/{content_id}/videos/{video_id}/schedules/{schedule_id}")
async def delete_video_schedule(
    request: Request,
    content_id: str,
    video_id: str,
    schedule_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("schedule.manage")),
):
    """Delete a schedule."""
    try:
        content_uuid = int(content_id)
        video_uuid = int(video_id)
        schedule_uuid = int(schedule_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="content_id, video_id, schedule_id must be int")

    # Verify video exists and belongs to this AR content
    video = await db.get(Video, video_uuid)
    if not video or video.ar_content_id != content_uuid:
        raise HTTPException(status_code=404, detail="Video not found or doesn't belong to this AR content")

    ar_content = await db.get(ARContent, content_uuid)
    if not getattr(current_user, 'is_super_admin', False):
        if ar_content is None or ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this AR content")

    # Get existing schedule
    schedule = await db.get(VideoScheduleModel, schedule_uuid)
    if not schedule or schedule.video_id != video_uuid:
        raise HTTPException(status_code=404, detail="Schedule not found")
    
    try:
        await db.delete(schedule)
        await db.commit()
        await invalidate_manifest(getattr(ar_content, "unique_id", None))
        
        return {"status": "deleted", "message": f"Schedule {schedule_uuid} deleted"}
        
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to delete schedule")


# Legacy endpoints (kept for backward compatibility)
@router.put("/videos/{video_id}")
async def update_video(
    request: Request,
    video_id: str,
    payload: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("video.manage")),
):
    """Legacy endpoint - use specific PATCH endpoints instead."""
    try:
        video_uuid = int(video_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="video_id must be int")

    v = await db.get(Video, video_uuid)
    if not v:
        raise HTTPException(status_code=404, detail="Video not found")

    ar_content = await db.get(ARContent, v.ar_content_id)
    if not getattr(current_user, 'is_super_admin', False):
        if ar_content is None or ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this video")

    for k, val in payload.items():
        if k not in _LEGACY_VIDEO_UPDATABLE_FIELDS or not hasattr(v, k):
            continue
        if k == "subscription_end" and isinstance(val, str) and val.strip():
            try:
                val = datetime.fromisoformat(val.replace("Z", "+00:00")).replace(tzinfo=None)
            except ValueError:
                raise HTTPException(status_code=400, detail="subscription_end must be an ISO-8601 datetime")
        setattr(v, k, val)
    await db.commit()
    await invalidate_manifest(getattr(ar_content, "unique_id", None) if ar_content else None)
    return {"status": "updated"}


@router.delete("/videos/{video_id}")
async def delete_video(
    request: Request,
    video_id: str,
    force: bool = Query(False, description="Detach this video from active/rotation rules before deleting"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("video.manage")),
):
    """Delete a video and its schedules, never leaving dangling references."""
    try:
        video_uuid = int(video_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="video_id must be int")

    v = await db.get(Video, video_uuid)
    if not v:
        raise HTTPException(status_code=404, detail="Video not found")

    ar_content = await db.get(ARContent, v.ar_content_id)
    if not getattr(current_user, 'is_super_admin', False):
        # An orphaned video must not bypass tenant isolation.
        if ar_content is None or ar_content.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this video")

    rules = []
    if ar_content is not None:
        rules = list((await db.execute(
            select(VideoRotationSchedule).where(
                VideoRotationSchedule.ar_content_id == ar_content.id
            )
        )).scalars().all())

    schedule_count = (await db.execute(
        select(func.count(VideoScheduleModel.id)).where(VideoScheduleModel.video_id == v.id)
    )).scalar_one()

    def is_used() -> dict:
        usage = {
            "active_video": bool(ar_content and ar_content.active_video_id == v.id),
            "rotation_rules": 0,
            "schedules": schedule_count,
        }
        for rule in rules:
            if rule.default_video_id == v.id:
                usage["rotation_rules"] += 1
            if any(str(entry) == str(v.id) for entry in rule.video_sequence or []):
                usage["rotation_rules"] += 1
            if any(
                str((entry or {}).get("video_id")) == str(v.id)
                for entry in rule.date_rules or []
                if isinstance(entry, dict)
            ):
                usage["rotation_rules"] += 1
        return usage

    usage = is_used()
    if any(usage.values()) and not force:
        raise HTTPException(
            status_code=409,
            detail="Video is used by an AR object and cannot be deleted until it is detached",
        )

    if any(usage.values()):
        replacement = None
        if ar_content is not None:
            candidates = (await db.execute(
                select(Video).where(
                    Video.ar_content_id == ar_content.id,
                    Video.id != v.id,
                    Video.is_active.is_(True),
                ).order_by(Video.rotation_order.asc(), Video.id.asc())
            )).scalars().all()
            replacement = next(
                (candidate for candidate in candidates if not candidate.subscription_end), None
            )
        if ar_content is not None and ar_content.active_video_id == v.id:
            ar_content.active_video_id = replacement.id if replacement else None
        for rule in rules:
            if rule.default_video_id == v.id:
                rule.default_video_id = replacement.id if replacement else None
            rule.video_sequence = [
                entry for entry in (rule.video_sequence or []) if str(entry) != str(v.id)
            ]
            rule.date_rules = [
                entry for entry in (rule.date_rules or [])
                if not (isinstance(entry, dict) and str(entry.get("video_id")) == str(v.id))
            ]
        v.is_active = False

    await db.delete(v)
    await db.commit()
    await invalidate_manifest(getattr(ar_content, "unique_id", None) if ar_content else None)
    return {"status": "deleted", "detached": any(usage.values())}
