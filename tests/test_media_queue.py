"""Unit checks for the durable media-processing queue."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest


@asynccontextmanager
async def _noop():
    yield


class _Result:
    def __init__(self, many=None, one=None, rowcount=0):
        self._many = list(many or [])
        self._one = one
        self.rowcount = rowcount

    def scalar_one_or_none(self):
        return self._one

    def scalars(self):
        outer = self

        class _Scalars:
            def all(self):
                return list(outer._many)

        return _Scalars()


class _Db:
    def __init__(self, results, get_map=None):
        self.results = list(results)
        self.get_map = get_map or {}
        self.added = []
        self.commits = 0
        self.flushes = 0

    async def execute(self, _stmt):
        return self.results.pop(0)

    async def get(self, _model, pk):
        return self.get_map.get(pk)

    def add(self, obj):
        self.added.append(obj)

    def begin_nested(self):
        return _noop()

    async def flush(self):
        self.flushes += 1

    async def commit(self):
        self.commits += 1


@pytest.mark.asyncio
async def test_enqueue_thumbnail_deduplicates_live_jobs():
    from app.services import media_queue

    existing = SimpleNamespace(id=7)
    db = _Db([_Result(one=existing)])
    assert await media_queue.enqueue_thumbnail(db, 3, 1) is existing
    assert db.added == []

    db = _Db([_Result(one=None)])
    job = await media_queue.enqueue_thumbnail(db, 3, 1)
    assert job.video_id == 3
    assert job.ar_content_id == 1
    assert job.status == "pending"
    assert db.added == [job]


@pytest.mark.asyncio
async def test_process_pending_uses_atomic_claim_and_common_handler(monkeypatch, tmp_path):
    from app.services import media_queue

    source = tmp_path / "video.mp4"
    source.write_bytes(b"fake video")

    job = SimpleNamespace(
        id=9, video_id=3, ar_content_id=None, status="processing", attempts=1,
        max_attempts=3, last_error=None, available_at=None, lease_until=None,
        worker_id=None,
    )
    video = SimpleNamespace(id=3, video_path=str(source), preview_url=None, thumbnail_path=None, status=None)
    db = _Db(
        [_Result(many=[9]), _Result(rowcount=1), _Result(many=[])],
        get_map={9: job, 3: video},
    )

    async def fake_thumbnail(*args, **kwargs):
        return {
            "status": "ready",
            "thumbnail_url": "/storage/preview.webp",
            "thumbnail_path": "/storage/preview_thumb.webp",
        }

    monkeypatch.setattr(media_queue.thumbnail_service, "generate_video_thumbnail", fake_thumbnail)

    assert await media_queue.process_pending(db, "worker-1") == 1
    assert job.status == "done"
    assert job.attempts == 1
    assert video.preview_url == "/storage/preview.webp"
    assert video.thumbnail_path == "/storage/preview_thumb.webp"


@pytest.mark.asyncio
async def test_missing_video_is_terminal_not_a_broken_video(monkeypatch):
    from app.services import media_queue

    job = SimpleNamespace(
        id=11, video_id=99, ar_content_id=None, status="processing", attempts=1,
        max_attempts=3, last_error=None, available_at=None, lease_until=None,
        worker_id="worker-1", completed_at=None,
    )
    db = _Db([], get_map={11: job})

    assert await media_queue.process_job(db, 11, "worker-1") is False
    assert job.status == "dead"
    assert "deleted" in job.last_error
    assert job.completed_at is not None
