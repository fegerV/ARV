"""PostgreSQL integration checks for the viewer playback resolver.

Skipped unless TEST_DATABASE_URL points at a disposable PostgreSQL database.
These tests exercise real SQL: sqlite tolerated SELECT DISTINCT + ORDER BY over
a joined column, PostgreSQL did not.
"""

import asyncio
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.models.ar_content import ARContent
from app.models.company import Company
from app.models.project import Project
from app.models.video import Video
from app.models.video_schedule import VideoSchedule
from app.models.video_rotation_schedule import VideoRotationSchedule
from app.services import video_scheduler

PG_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not PG_URL, reason="TEST_DATABASE_URL required"),
]

NOW = datetime(2026, 3, 29, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="session")
def pg_engine():
    env = dict(os.environ, DATABASE_URL=PG_URL)
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env=env, check=True, capture_output=True, text=True,
    )
    engine = create_async_engine(PG_URL, poolclass=NullPool)
    yield engine
    asyncio.run(engine.dispose())


@pytest.fixture
async def pg_factory(pg_engine):
    async with pg_engine.begin() as connection:
        await connection.exec_driver_sql(
            "TRUNCATE media_jobs, video_schedules, video_rotation_schedules, "
            "ar_content, videos, projects, companies RESTART IDENTITY CASCADE"
        )
    factory = async_sessionmaker(pg_engine, expire_on_commit=False)
    async with factory() as session:
        session.add(Company(id=1, name="QA", slug="qa"))
        await session.flush()
        session.add(Project(id=1, name="P", company_id=1))
        await session.flush()
        for content_id in (1, 2):
            session.add(ARContent(
                id=content_id, project_id=1, company_id=1,
                order_number=f"QA-{content_id}", unique_id=str(uuid4()),
                status="ready", duration_years=1,
            ))
        await session.flush()
        await session.commit()
    yield factory


async def _add_video(session, video_id, *, content_id=1, active=True, expired=False):
    session.add(Video(
        id=video_id, ar_content_id=content_id, filename=f"v{video_id}.mp4",
        video_url=f"/v/{video_id}.mp4", is_active=active, status="ready",
        subscription_end=(NOW - timedelta(days=1)).replace(tzinfo=None) if expired else None,
    ))
    await session.flush()


async def _add_window(session, video_id, start, end, status="active"):
    session.add(VideoSchedule(
        video_id=video_id, start_time=start, end_time=end,
        status=status,
    ))


@pytest.mark.asyncio
async def test_next_boundary_uses_timezone_windows_and_expiry_without_mutation(pg_factory, monkeypatch):
    async def configured_zone(_db):
        return "Europe/Berlin"
    monkeypatch.setattr(video_scheduler, "resolve_playback_timezone", configured_zone)
    async with pg_factory() as session:
        await _add_video(session, 30)
        session.add(VideoRotationSchedule(ar_content_id=1, rotation_type="weekly_cycle",
            video_sequence=[30], is_active=True))
        await session.commit()
        # DST starts today: next local midnight is 22:00 UTC, not 23:00.
        boundary = await video_scheduler.next_playback_boundary(1, session, NOW + timedelta(days=30), NOW)
        assert boundary == datetime(2026, 3, 29, 22, tzinfo=timezone.utc)
        await _add_window(session, 30, NOW + timedelta(hours=1), NOW + timedelta(hours=2))
        await session.commit()
        assert await video_scheduler.next_playback_boundary(1, session, NOW + timedelta(days=30), NOW) == NOW + timedelta(hours=1)
        assert await video_scheduler.next_playback_boundary(1, session, NOW + timedelta(minutes=10), NOW) == NOW + timedelta(minutes=10)
        content = await session.get(ARContent, 1)
        assert content.rotation_state in (None, 0)


@pytest.mark.asyncio
async def test_schedules_dedupe_order_and_filters(pg_factory):
    async with pg_factory() as session:
        await _add_video(session, 10)
        await _add_video(session, 11)
        await _add_video(session, 12, active=False)
        await _add_video(session, 13, expired=True)
        await _add_video(session, 14)
        await _add_video(session, 15)
        await _add_video(session, 16)
        await _add_video(session, 20, content_id=2)

        # video 10: two overlapping active windows; earliest starts 10:00.
        await _add_window(session, 10, NOW - timedelta(hours=2), NOW + timedelta(hours=2))
        await _add_window(session, 10, NOW - timedelta(hours=1), NOW + timedelta(hours=1))
        await _add_window(session, 11, NOW - timedelta(minutes=30), NOW + timedelta(hours=1))
        await _add_window(session, 12, NOW - timedelta(hours=1), NOW + timedelta(hours=1))
        await _add_window(session, 13, NOW - timedelta(hours=1), NOW + timedelta(hours=1))
        await _add_window(session, 14, NOW - timedelta(hours=1), NOW + timedelta(hours=1), "inactive")
        await _add_window(session, 15, NOW - timedelta(hours=3), NOW - timedelta(hours=1))
        await _add_window(session, 16, NOW + timedelta(hours=1), NOW + timedelta(hours=3))
        await _add_window(session, 20, NOW - timedelta(hours=1), NOW + timedelta(hours=1))
        await session.commit()

    async with pg_factory() as session:
        videos = await video_scheduler.get_videos_with_active_schedules(1, session, NOW)
        ids = [video.id for video in videos]
        assert ids == [10, 11]
        assert len(ids) == len(set(ids))  # no duplicates on overlapping windows

        result = await video_scheduler.get_active_video(1, session, at=NOW, timezone_name="UTC")
        assert result["source"] == "schedule"
        assert result["video"].id == 10
        assert result["schedule_id"] is not None

        content = await session.get(ARContent, 1)
        assert content.rotation_state in (None, 0)  # resolver never mutates state


@pytest.mark.asyncio
async def test_no_schedule_falls_back_to_active_video(pg_factory):
    async with pg_factory() as session:
        await _add_video(session, 30)
        await session.commit()

    async with pg_factory() as session:
        result = await video_scheduler.get_active_video(1, session, at=NOW, timezone_name="UTC")
        assert result is not None
        assert result["video"].id == 30
        assert result["source"] in ("active_default", "rotation", "fallback")


@pytest.mark.asyncio
async def test_legacy_schedule_upgrade_preserves_data(pg_factory):
    async with pg_factory() as session:
        await _add_video(session, 40)
        await session.commit()

    def migrate(*arguments):
        subprocess.run(
            [sys.executable, "-m", "alembic", *arguments],
            env=dict(os.environ, DATABASE_URL=PG_URL), check=True,
        )

    migrate("downgrade", "20261129_1000_add_analytics_event_id")
    try:
        async with pg_factory() as session:
            await session.execute(text("""
                INSERT INTO video_schedules
                    (id, video_id, schedule_type, start_date, end_date, days_of_week,
                     is_active, start_time, end_time, status, description, created_at, updated_at)
                VALUES (40, 40, 'legacy-custom', '2026-01-01', '2027-01-01', '[1, 3]',
                        false, '2026-03-29T10:00:00Z', '2026-03-29T14:00:00Z',
                        'inactive', 'preserve me', '2026-01-01', '2026-01-01')
            """))
            await session.commit()
            before = (await session.execute(text("SELECT * FROM video_schedules WHERE id=40"))).mappings().one()
        migrate("upgrade", "head")
        async with pg_factory() as session:
            after = (await session.execute(text("SELECT * FROM video_schedules WHERE id=40"))).mappings().one()
            assert dict(after) == dict(before)
            await _add_window(session, 40, NOW, NOW + timedelta(hours=1))
            await session.commit()
        # Rollback also works after current ORM rows have been inserted.
        migrate("downgrade", "20261129_1000_add_analytics_event_id")
        async with pg_factory() as session:
            after = (await session.execute(text("SELECT * FROM video_schedules WHERE id=40"))).mappings().one()
            assert dict(after) == dict(before)
    finally:
        migrate("upgrade", "head")


@pytest.mark.asyncio
async def test_schedule_create_and_edit_api_on_migrated_postgres(pg_factory):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.api.routes.auth import get_current_active_user
    from app.api.routes.videos import router
    from app.core.database import get_db

    async with pg_factory() as session:
        await _add_video(session, 50)
        await session.commit()

    async def database():
        async with pg_factory() as session:
            yield session

    application = FastAPI()
    application.include_router(router, prefix="/api/videos")
    application.dependency_overrides[get_db] = database
    application.dependency_overrides[get_current_active_user] = lambda: SimpleNamespace(
        id=1, company_id=1, role="admin", is_super_admin=False,
    )
    url = "/api/videos/ar-content/1/videos/50/schedules"
    async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as client:
        created = await client.post(url, json={
            "video_id": 50, "start_time": "2026-03-29T12:00:00Z",
            "end_time": "2026-03-29T13:00:00Z", "description": "created",
        })
        assert created.status_code == 200, created.text
        schedule_id = created.json()["id"]
        updated = await client.patch(f"{url}/{schedule_id}", json={
            "end_time": "2026-03-29T14:00:00Z", "description": "edited",
        })
        assert updated.status_code == 200, updated.text
        assert updated.json()["description"] == "edited"
        listed = await client.get(url)
        assert listed.status_code == 200, listed.text
        assert listed.json() == [updated.json()]
    async with pg_factory() as session:
        schedule = await session.get(VideoSchedule, schedule_id)
        assert schedule.end_time == NOW + timedelta(hours=2)
        assert schedule.description == "edited"
