"""Unit checks for the durable media-processing queue."""

from types import SimpleNamespace

import pytest


class _Result:
    def __init__(self, many=None, one=None):
        self._many = list(many or [])
        self._one = one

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
async def test_process_pending_marks_done_and_retries_failed_jobs(monkeypatch):
    from app.services import media_queue

    job = SimpleNamespace(id=9, video_id=3, ar_content_id=None, status="pending", attempts=0, last_error=None)
    video = SimpleNamespace(id=3, video_path="/storage/video.mp4", preview_url=None)
    db = _Db([_Result(many=[job])], get_map={3: video})

    async def fake_thumbnail(**kwargs):
        return {"status": "ready", "thumbnail_url": "/storage/preview.webp"}

    monkeypatch.setattr(media_queue.thumbnail_service, "generate_video_thumbnail", fake_thumbnail)

    assert await media_queue.process_pending(db) == 1
    assert job.status == "done"
    assert job.attempts == 1
    assert video.preview_url == "/storage/preview.webp"
    assert db.commits == 2  # claim + completion

    failing = SimpleNamespace(id=10, video_id=4, ar_content_id=None, status="failed", attempts=1, last_error=None)
    bad_video = SimpleNamespace(id=4, video_path=None, preview_url=None)
    db = _Db([_Result(many=[failing])], get_map={4: bad_video})

    assert await media_queue.process_pending(db) == 1
    assert failing.status == "failed"
    assert failing.attempts == 2
    assert "missing" in failing.last_error
