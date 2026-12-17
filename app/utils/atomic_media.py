"""Atomic media staging and replacement helpers.

Uploads are streamed to a temporary file next to the destination, verified
(image integrity / video probe / checksum), and only then swapped into place.
The previously working file is kept as a backup until the database commit
succeeds, so a failed upload or a failed commit never destroys working media.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
from pathlib import Path
from uuid import uuid4

import aiofiles
from fastapi import HTTPException
from PIL import Image

from app.utils.video_utils import get_video_metadata


_content_locks: dict[tuple[int, int], asyncio.Lock] = {}


def content_media_lock(content_id: int) -> asyncio.Lock:
    """Serialize media replacements for one content item within this process.

    PostgreSQL deployments additionally take a row lock; SQLite ignores
    ``FOR UPDATE``, so this in-process lock keeps concurrent replacements
    consistent in single-worker/test deployments.
    """
    key = (id(asyncio.get_running_loop()), content_id)
    lock = _content_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _content_locks[key] = lock
    return lock


def atomic_write_bytes(destination: Path, data: bytes) -> None:
    """Write bytes to a temp file in the same directory and atomically replace."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp_path = destination.with_name(f".{destination.name}.{uuid4().hex}.part")
    try:
        with temp_path.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, destination)
    finally:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)


async def _seek_start(upload_file) -> None:
    seek = getattr(upload_file, "seek", None)
    if seek is None:
        return
    try:
        result = seek(0)
        if asyncio.iscoroutine(result):
            await result
    except Exception:
        pass


class StagedMedia:
    """A verified upload staged next to its final destination."""

    def __init__(
        self,
        temp_path: Path,
        destination: Path,
        checksum: str,
        size_bytes: int,
    ) -> None:
        self.temp_path = temp_path
        self.destination = destination
        self.checksum = checksum
        self.size_bytes = size_bytes
        self.backup_path: Path | None = None
        self.installed = False

    def install(self) -> None:
        """Swap the staged file into place, keeping the old file as backup."""
        if self.installed:
            return
        if self.destination.exists():
            backup = self.destination.with_name(
                f".{self.destination.name}.{uuid4().hex}.bak"
            )
            shutil.copy2(self.destination, backup)
            self.backup_path = backup
        try:
            os.replace(self.temp_path, self.destination)
        except Exception:
            if self.backup_path is not None:
                self.backup_path.unlink(missing_ok=True)
                self.backup_path = None
            self.temp_path.unlink(missing_ok=True)
            raise
        self.installed = True

    def rollback(self) -> None:
        """Restore the previous working file after a failed commit."""
        try:
            if self.installed:
                if self.backup_path is not None and self.backup_path.exists():
                    os.replace(self.backup_path, self.destination)
                else:
                    self.destination.unlink(missing_ok=True)
        finally:
            self.installed = False
            self.temp_path.unlink(missing_ok=True)
            if self.backup_path is not None:
                self.backup_path.unlink(missing_ok=True)
                self.backup_path = None

    def discard(self) -> None:
        """Drop the staged file without touching the destination."""
        self.temp_path.unlink(missing_ok=True)

    def finalize(self) -> None:
        """Drop the backup once the new file is committed."""
        self.temp_path.unlink(missing_ok=True)
        if self.backup_path is not None:
            self.backup_path.unlink(missing_ok=True)
            self.backup_path = None
        self.installed = False


async def stage_upload(
    upload_file,
    destination: Path,
    *,
    max_bytes: int | None = None,
    too_large_detail: str | None = None,
) -> StagedMedia:
    """Stream an UploadFile to a temp file and compute its identity.

    The destination is not touched. Raises HTTPException on size/IO errors.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp_path = destination.with_name(f".{destination.name}.{uuid4().hex}.part")
    await _seek_start(upload_file)
    digest = hashlib.sha256()
    size = 0
    too_large = False
    try:
        async with aiofiles.open(temp_path, "wb") as handle:
            while chunk := await upload_file.read(1024 * 1024):
                size += len(chunk)
                if max_bytes is not None and size > max_bytes:
                    too_large = True
                    break
                digest.update(chunk)
                await handle.write(chunk)
        if too_large:
            temp_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=413,
                detail=too_large_detail
                or f"File too large. Maximum size: {(max_bytes or 0) // (1024 * 1024)}MB",
            )
        if size == 0:
            temp_path.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="Uploaded file is empty")
    except HTTPException:
        raise
    except Exception as exc:
        temp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"Failed to save file: {exc}")
    return StagedMedia(temp_path, destination, digest.hexdigest(), size)


async def verify_staged_image(staged: StagedMedia) -> None:
    """Reject a staged image that PIL cannot fully decode."""
    try:
        with Image.open(staged.temp_path) as image:
            image.verify()
        with Image.open(staged.temp_path) as image:
            image.load()
            if image.width <= 0 or image.height <= 0:
                raise ValueError("empty image dimensions")
    except Exception as exc:
        staged.discard()
        raise HTTPException(status_code=400, detail=f"Invalid image file: {exc}")


async def verify_staged_video(staged: StagedMedia) -> dict:
    """Reject a staged video that ffprobe cannot read (when ffprobe exists).

    ``get_video_metadata`` falls back to zeroed metadata when ffprobe is not
    installed, so local environments without ffmpeg still work.
    """
    try:
        metadata = await get_video_metadata(str(staged.temp_path))
    except Exception as exc:
        staged.discard()
        raise HTTPException(status_code=400, detail=f"Invalid video file: {exc}")
    return metadata
