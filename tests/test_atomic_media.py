"""Unit checks for staged atomic media replacement helpers."""

from pathlib import Path

import pytest
from fastapi import HTTPException

from app.utils.atomic_media import StagedMedia, atomic_write_bytes, stage_upload


class _Upload:
    def __init__(self, chunks, filename="file.bin"):
        self.filename = filename
        self._chunks = list(chunks)

    async def read(self, _size):
        if not self._chunks:
            return b""
        return self._chunks.pop(0)

    async def seek(self, _position):
        return None


@pytest.mark.asyncio
async def test_stage_upload_does_not_touch_destination(tmp_path):
    destination = tmp_path / "photo.png"
    destination.write_bytes(b"working-version")

    staged = await stage_upload(_Upload([b"new-", b"version"]), destination)
    assert staged.checksum and len(staged.checksum) == 64
    assert staged.size_bytes == len(b"new-version")
    assert destination.read_bytes() == b"working-version"
    assert staged.temp_path.exists()

    staged.install()
    assert destination.read_bytes() == b"new-version"
    backup = staged.backup_path
    assert backup is not None and backup.exists()

    staged.rollback()
    assert destination.read_bytes() == b"working-version"
    assert not staged.temp_path.exists()
    assert not backup.exists()


@pytest.mark.asyncio
async def test_finalize_removes_backup_after_commit(tmp_path):
    destination = tmp_path / "video.mp4"
    destination.write_bytes(b"old")
    staged = await stage_upload(_Upload([b"new"]), destination)
    staged.install()
    staged.finalize()
    assert destination.read_bytes() == b"new"
    leftovers = [p.name for p in tmp_path.iterdir() if p.name != "video.mp4"]
    assert leftovers == []


@pytest.mark.asyncio
async def test_stage_upload_rejects_empty_and_oversized_without_touching_destination(tmp_path):
    destination = tmp_path / "photo.png"
    destination.write_bytes(b"working")

    with pytest.raises(HTTPException) as empty_error:
        await stage_upload(_Upload([]), destination)
    assert empty_error.value.status_code == 400
    assert destination.read_bytes() == b"working"

    with pytest.raises(HTTPException) as large_error:
        await stage_upload(_Upload([b"12345"]), destination, max_bytes=4)
    assert large_error.value.status_code == 413
    assert destination.read_bytes() == b"working"
    assert [p.name for p in tmp_path.iterdir()] == ["photo.png"]


def test_atomic_write_bytes_replaces_and_leaves_no_temp(tmp_path):
    destination = tmp_path / "thumbnail.webp"
    destination.write_bytes(b"old")
    atomic_write_bytes(destination, b"new-bytes")
    assert destination.read_bytes() == b"new-bytes"
    assert [p.name for p in tmp_path.iterdir()] == ["thumbnail.webp"]


def test_staged_media_discard_keeps_destination(tmp_path):
    destination = tmp_path / "photo.png"
    destination.write_bytes(b"working")
    staged = StagedMedia(tmp_path / "temp.part", destination, "0" * 64, 7)
    staged.temp_path.write_bytes(b"working")
    staged.discard()
    assert destination.read_bytes() == b"working"
    assert not staged.temp_path.exists()
