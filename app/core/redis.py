import redis.asyncio as redis
from app.core.config import settings

redis_client = redis.from_url(
    settings.REDIS_URL or "redis://redis:6379/0",
    encoding="utf-8",
    decode_responses=True,
    # Redis is optional for playback. Bound outages so a manifest request
    # can reach the database within the client's refresh timeout.
    socket_connect_timeout=1.0,
    socket_timeout=1.0,
)
