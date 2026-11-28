"""PostgreSQL integration checks for media queue concurrency and recovery.

Skipped unless TEST_DATABASE_URL points at a disposable PostgreSQL database.
The migration (not create_all) creates the partial unique index, so the fixture
runs `alembic upgrade head` on the target database.
"""

import asyncio
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.models.ar_content import ARContent
from app.models.company import Company
from app.models.media_job import MediaJob
from app.models.project import Project
from app.models.video import Video
from app.services import media_queue

PG_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not PG_URL, reason="TEST_DATABASE_URL required"),
]


@pytest.fixture(scope="session")
def pg_engine():
    env = dict(os.environ, DATABASE_URL=PG_URL)
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    engine = create_async_engine(PG_URL, poolclass=NullPool)
    yield engine
    asyncio.run(engine.dispose())


@pytest.fixture
async def pg_factory(pg_engine):
    async with pg_engine.begin() as connection:
        await connection.execute(
            select(MediaJob).where(MediaJob.id.isnot(None))
        )  # ensure connectivity before TRUNCATE
        await connection.exec_driver_sql(
            "TRUNCATE media_jobs, videos, ar_content, projects, companies RESTART IDENTITY CASCADE"
        )
    factory = async_sessionmaker(pg_engine, expire_on_commit=False)
    async with factory() as session:
        schema = f"qa_{uuid4().hex[:8]}"
        session.add(Company(id=1, name=schema, slug=schema))
        session.add(Project(id=1, name="QA", company_id=1))
        session.add(ARContent(
            id=1, project_id=1, company_id=1, order_number="QA-1",
            unique_id=str(uuid4()), status="ready", duration_years=1,
        ))
        session.add(Video(
            id=1, ar_content_id=1, filename="qa.mp4", video_path="/tmp/qa.mp4",
            status="uploaded", is_active=True,
        ))
        await session.commit()
    yield factory


@pytest.mark.asyncio
async def test_concurrent_claim_processes_job_once(pg_factory):
    async with pg_factory() as session:
        session.add(MediaJob(id=1, video_id=1, ar_content_id=1, status="pending", attempts=0))
        await session.commit()

    async with pg_factory() as first, pg_factory() as second:
        winner = await media_queue._claim(first, 1, "worker-a")
        loser = await media_queue._claim(second, 1, "worker-b")
        assert winner is True
        assert loser is False

    async with pg_factory() as session:
        job = await session.get(MediaJob, 1)
        assert job.status == "processing"
        assert job.worker_id == "worker-a"


@pytest.mark.asyncio
async def test_stuck_leases_recover_and_exhausted_jobs_go_dead(pg_factory):
    past = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=5)
    async with pg_factory() as session:
        session.add(MediaJob(
            id=1, video_id=1, ar_content_id=1, status="processing", worker_id="gone",
            lease_until=past, attempts=1, max_attempts=3,
        ))
        session.add(MediaJob(
            id=2, video_id=1, ar_content_id=1, status="processing", worker_id="gone",
            lease_until=past, attempts=3, max_attempts=3,
        ))
        await session.commit()

    async with pg_factory() as session:
        assert await media_queue.requeue_expired(session) == 2

    async with pg_factory() as session:
        first = await session.get(MediaJob, 1)
        second = await session.get(MediaJob, 2)
        assert first.status == "pending" and first.worker_id is None
        assert second.status == "dead" and second.completed_at is not None


@pytest.mark.asyncio
async def test_force_regeneration_reuses_live_job(pg_factory):
    async with pg_factory() as session:
        first = await media_queue.enqueue_thumbnail(session, 1, 1)
        again = await media_queue.enqueue_thumbnail(session, 1, 1, force=True)
        assert first is not None and again.id == first.id
        await session.commit()

    async with pg_factory() as session:
        jobs = (await session.execute(select(MediaJob))).scalars().all()
        assert len(jobs) == 1
