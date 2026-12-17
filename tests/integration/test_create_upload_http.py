"""Real HTTP + real database acceptance for creation and the media queue."""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import Column, MetaData, Table, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.auth import get_current_active_user
from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models.ar_content import ARContent
from app.models.company import Company
from app.models.media_job import MediaJob
from app.models.project import Project
from app.models.video import Video
from app.services import media_queue


@pytest.fixture
def qa_env(tmp_path, monkeypatch):
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

    async def _create():
        async with engine.begin() as connection:
            for name, table in Base.metadata.tables.items():
                if name == "ar_content":
                    continue  # SQLite rejects the model's subquery CHECK
                try:
                    await connection.run_sync(table.create)
                except Exception:
                    pass
            source = Base.metadata.tables["ar_content"]
            simplified = Table(
                "ar_content",
                MetaData(),
                *[
                    Column(c.name, c.type, primary_key=c.primary_key, nullable=c.nullable)
                    for c in source.columns
                ],
            )
            await connection.run_sync(simplified.create)

    asyncio.run(_create())
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    monkeypatch.setattr(settings, "STORAGE_BASE_PATH", str(tmp_path))
    monkeypatch.setattr(settings, "PUBLIC_URL", "http://testserver")

    async def override_db():
        async with factory() as session:
            yield session

    async def admin_user():
        return SimpleNamespace(
            id=1, email="qa@test.local", full_name="QA", role="admin",
            company_id=1, is_super_admin=True, is_active=True,
        )

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_active_user] = admin_user

    async def seed():
        async with factory() as session:
            session.add(Company(id=1, name="QA studio", slug="qa-studio"))
            session.add(Project(id=1, name="QA portrait", company_id=1))
            await session.commit()

    asyncio.run(seed())
    yield factory, tmp_path
    app.dependency_overrides.clear()
    asyncio.run(engine.dispose())


@pytest.mark.asyncio
async def test_http_create_photo_video_qr_manifest_and_queue(qa_env, monkeypatch):
    factory, tmp_path = qa_env

    async def fake_thumbnail(*args, **kwargs):
        return {
            "status": "ready",
            "thumbnail_url": "/storage/preview.webp",
            "thumbnail_path": "/storage/preview_thumb.webp",
        }

    monkeypatch.setattr(media_queue.thumbnail_service, "generate_video_thumbnail", fake_thumbnail)

    photo = (Path(__file__).resolve().parents[2] / "test_data" / "valid_test_image.png").read_bytes()
    video = (Path(__file__).resolve().parents[2] / "test_data" / "test_video.mp4").read_bytes()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post(
            "/api/companies/1/projects/1/ar-content",
            data={"duration_years": "1", "auto_enhance": "false", "customer_name": "QA"},
            files={
                "photo_file": ("marker.png", photo, "image/png"),
                "video_file": ("story.mp4", video, "video/mp4"),
            },
        )
        assert response.status_code in (200, 201), response.text
        payload = response.json()
        assert payload["id"] > 0
        assert payload["qr_code_url"]
        assert payload["public_link"].startswith("/view/")

        manifest = await client.get(f"/api/viewer/ar/{payload['public_link'].split('/')[-1]}/manifest")
        assert manifest.status_code == 200, manifest.text
        assert manifest.json()["manifest_version"] == "1"
        import hashlib
        assert manifest.json()["marker_checksum"] == hashlib.sha256(photo).hexdigest()
        assert manifest.json()["video"]["video_checksum"] == hashlib.sha256(video).hexdigest()
        assert manifest.json()["next_change_at"]
        key = str(uuid4())
        first_upload = await client.post(f"/api/videos/ar-content/{payload['id']}/videos",
            files={"videos": ("extra.mp4", video, "video/mp4")}, headers={"Idempotency-Key": key})
        assert first_upload.status_code == 200, first_upload.text
        repeated = await client.post(f"/api/videos/ar-content/{payload['id']}/videos",
            files={"videos": ("extra.mp4", video, "video/mp4")}, headers={"Idempotency-Key": key})
        assert repeated.status_code == 200, repeated.text
        assert repeated.json()["videos"][0]["id"] == first_upload.json()["videos"][0]["id"]

    async with factory() as session:
        content = await session.get(ARContent, payload["id"])
        assert content is not None
        assert content.unique_id in payload["public_link"]
        video_row = (await session.execute(
            select(Video).where(Video.ar_content_id == content.id)
        )).scalars().first()
        assert video_row is not None
        # A video file is not an image: until the thumbnail job runs there must
        # be no preview_url, otherwise every admin <img> renders broken.
        assert video_row.preview_url is None
        jobs = (await session.execute(
            select(MediaJob).where(MediaJob.video_id == video_row.id)
        )).scalars().all()
        assert len(jobs) == 1
        assert jobs[0].video_id == video_row.id  # regression: must not be NULL
        assert jobs[0].ar_content_id == content.id

    async with factory() as session:
        assert await media_queue.process_pending(session, "qa-worker") >= 1

    async with factory() as session:
        job = (await session.execute(
            select(MediaJob).where(MediaJob.video_id == video_row.id)
        )).scalars().first()
        updated = await session.get(Video, video_row.id)
        assert job.status == "done"
        assert updated.preview_url == "/storage/preview.webp"


@pytest.mark.asyncio
async def test_retried_create_with_same_key_returns_the_same_object(qa_env, monkeypatch):
    """A lost create response must not produce a second AR object."""
    factory, _ = qa_env

    async def fake_thumbnail(*args, **kwargs):
        return {"status": "ready", "thumbnail_url": "/p.webp", "thumbnail_path": "/p_thumb.webp"}

    monkeypatch.setattr(media_queue.thumbnail_service, "generate_video_thumbnail", fake_thumbnail)

    photo = (Path(__file__).resolve().parents[2] / "test_data" / "valid_test_image.png").read_bytes()
    video = (Path(__file__).resolve().parents[2] / "test_data" / "test_video.mp4").read_bytes()
    key = "create-retry-0123456789abcdef"

    def files():
        return {
            "photo_file": ("marker.png", photo, "image/png"),
            "video_file": ("story.mp4", video, "video/mp4"),
        }

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        first = await client.post(
            "/api/companies/1/projects/1/ar-content",
            data={"duration_years": "1", "auto_enhance": "false"},
            files=files(),
            headers={"Idempotency-Key": key},
        )
        assert first.status_code in (200, 201), first.text

        second = await client.post(
            "/api/companies/1/projects/1/ar-content",
            data={"duration_years": "1", "auto_enhance": "false"},
            files=files(),
            headers={"Idempotency-Key": key},
        )
        assert second.status_code in (200, 201), second.text
        assert second.json()["id"] == first.json()["id"]
        assert second.json()["unique_id"] == first.json()["unique_id"]
        assert second.json()["public_link"] == first.json()["public_link"]

        rejected = await client.post(
            "/api/companies/1/projects/1/ar-content",
            data={"duration_years": "1", "auto_enhance": "false"},
            files=files(),
            headers={"Idempotency-Key": "too-short"},
        )
        assert rejected.status_code == 400, rejected.text

    async with factory() as session:
        contents = (await session.execute(select(ARContent))).scalars().all()
        assert len(contents) == 1
        assert contents[0].creation_key == key
        videos = (await session.execute(select(Video))).scalars().all()
        assert len(videos) == 1


@pytest.mark.asyncio
async def test_recovery_drains_more_than_one_batch_and_stuck_processing(qa_env, monkeypatch):
    factory, tmp_path = qa_env

    async def fake_thumbnail(*args, **kwargs):
        return {"status": "ready", "thumbnail_url": "/p.webp", "thumbnail_path": "/p_thumb.webp"}

    monkeypatch.setattr(media_queue.thumbnail_service, "generate_video_thumbnail", fake_thumbnail)

    async with factory() as session:
        for index in range(12):
            path = tmp_path / f"v{index}.mp4"
            path.write_bytes(b"x")
            session.add(Video(
                id=index + 1, ar_content_id=1, filename=f"v{index}.mp4",
                video_path=str(path), status="uploaded",
            ))
            job = MediaJob(
                id=index + 1, video_id=index + 1, status="pending", attempts=0,
            )
            if index == 11:
                job.status = "processing"
                job.lease_until = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=5)
            session.add(job)
        await session.commit()

    async with factory() as session:
        requeued = await media_queue.requeue_expired(session)
        assert requeued == 1, f"expected the stuck job to be requeued, got {requeued}"
        processed = await media_queue.process_pending(session, "recovery")
        assert processed == 12

    async with factory() as session:
        from sqlalchemy import select
        statuses = (await session.execute(select(MediaJob.status))).scalars().all()
        assert statuses.count("done") == 12


@pytest.mark.asyncio
async def test_atomic_claim_prevents_double_processing(qa_env):
    factory, _ = qa_env
    async with factory() as session:
        session.add(MediaJob(id=1, video_id=1, status="pending", attempts=0))
        await session.commit()

    async with factory() as first:
        assert await media_queue._claim(first, 1, "worker-a") is True
    async with factory() as second:
        assert await media_queue._claim(second, 1, "worker-b") is False


@pytest.mark.asyncio
async def test_missing_file_and_deleted_video_are_not_marked_as_broken_source(qa_env):
    factory, tmp_path = qa_env
    async with factory() as session:
        session.add(Video(
            id=1, ar_content_id=1, filename="missing.mp4",
            video_path=str(tmp_path / "does-not-exist.mp4"), status="uploaded",
        ))
        session.add(MediaJob(
            id=1, video_id=1, status="processing", worker_id="worker",
            lease_until=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=2),
            attempts=1, max_attempts=3,
        ))
        session.add(MediaJob(
            id=2, video_id=99, status="processing", worker_id="worker",
            lease_until=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=2),
            attempts=1, max_attempts=3,
        ))
        await session.commit()

    async with factory() as session:
        await media_queue.process_job(session, 1, "worker")
    async with factory() as session:
        await media_queue.process_job(session, 2, "worker")

    async with factory() as session:
        from sqlalchemy import select
        jobs = {j.id: j for j in (await session.execute(select(MediaJob))).scalars().all()}
        video = await session.get(Video, 1)
        assert jobs[1].status == "failed"
        assert video.status == "uploaded"  # preview failure != broken video
        assert jobs[2].status == "dead"
