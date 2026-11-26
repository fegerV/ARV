import pytest

from app.services import manifest_cache


class _FakeRedis:
    def __init__(self):
        self.deleted: list[str] = []
        self.fail = False

    async def delete(self, key: str) -> None:
        if self.fail:
            raise RuntimeError("redis unavailable")
        self.deleted.append(key)


@pytest.mark.asyncio
async def test_invalidate_manifest_uses_public_id_key(monkeypatch):
    redis = _FakeRedis()
    monkeypatch.setattr(manifest_cache, "redis_client", redis)

    await manifest_cache.invalidate_manifest("public-uid")

    assert redis.deleted == ["manifest:public-uid"]


@pytest.mark.asyncio
async def test_invalidate_manifest_ignores_empty_id_and_redis_outage(monkeypatch):
    redis = _FakeRedis()
    redis.fail = True
    monkeypatch.setattr(manifest_cache, "redis_client", redis)

    await manifest_cache.invalidate_manifest(None)
    await manifest_cache.invalidate_manifest("public-uid")

    assert redis.deleted == []
