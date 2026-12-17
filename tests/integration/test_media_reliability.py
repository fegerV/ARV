"""HTTP acceptance for atomic, idempotent media replacement and parallel uploads."""

import asyncio
import hashlib
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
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


TEST_DATA = Path(__file__).resolve().parents[2] / "test_data"
PHOTO = (TEST_DATA / "valid_test_image.png").read_bytes()
VIDEO = (TEST_DATA / "test_video.mp4").read_bytes()


async def _create_schema(engine) -> None:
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


def _wire_app(factory, tmp_path, monkeypatch):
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


@pytest.fixture
def qa_env(tmp_path, monkeypatch):
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    asyncio.run(_create_schema(engine))
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    _wire_app(factory, tmp_path, monkeypatch)

    async def seed():
        async with factory() as session:
            session.add(Company(id=1, name="QA studio", slug="qa-studio"))
            session.add(Project(id=1, name="QA portrait", company_id=1))
            await session.commit()

    asyncio.run(seed())
    yield factory, tmp_path
    app.dependency_overrides.clear()
    asyncio.run(engine.dispose())


@pytest.fixture
def file_qa_env(tmp_path, monkeypatch):
    """File-backed SQLite so two concurrent requests use separate connections."""
    db_path = tmp_path / "parallel.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    asyncio.run(_create_schema(engine))
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    _wire_app(factory, tmp_path, monkeypatch)

    async def seed():
        async with factory() as session:
            session.add(Company(id=1, name="QA studio", slug="qa-studio"))
            session.add(Project(id=1, name="QA portrait", company_id=1))
            await session.commit()

    asyncio.run(seed())
    yield factory, tmp_path
    app.dependency_overrides.clear()
    asyncio.run(engine.dispose())


def _png_bytes() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (320, 240), (180, 40, 60)).save(buffer, format="PNG")
    return buffer.getvalue()


async def _create_content(client: httpx.AsyncClient) -> dict:
    response = await client.post(
        "/api/companies/1/projects/1/ar-content",
        data={"duration_years": "1", "auto_enhance": "false", "customer_name": "QA"},
        files={
            "photo_file": ("marker.png", PHOTO, "image/png"),
            "video_file": ("story.mp4", VIDEO, "video/mp4"),
        },
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


def _leftovers(directory: Path) -> list[str]:
    return [
        p.name for p in directory.iterdir()
        if p.name.endswith((".part", ".bak"))
    ]


@pytest.mark.asyncio
async def test_photo_replacement_is_atomic_and_idempotent(qa_env):
    factory, _ = qa_env
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        created = await _create_content(client)
        content_id = created["id"]
        unique_id = created["unique_id"]
        url = f"/api/companies/1/projects/1/ar-content/{content_id}/photo"
        new_photo = _png_bytes()

        replaced = await client.patch(url, files={"photo": ("marker.png", new_photo, "image/png")})
        assert replaced.status_code == 200, replaced.text

        async with factory() as session:
            content = await session.get(ARContent, content_id)
            photo_path = Path(content.photo_path)
            expected = hashlib.sha256(new_photo).hexdigest()
            assert content.marker_checksum == expected
            assert content.marker_size_bytes == len(new_photo)
        assert photo_path.read_bytes() == new_photo
        assert _leftovers(photo_path.parent) == []

        manifest = await client.get(f"/api/viewer/ar/{unique_id}/manifest")
        assert manifest.status_code == 200, manifest.text
        payload = manifest.json()
        assert payload["marker_checksum"] == expected
        assert payload["marker_revision"] == expected

        # Retrying the same upload after a lost response is a no-op.
        mtime = photo_path.stat().st_mtime_ns
        retry = await client.patch(url, files={"photo": ("marker.png", new_photo, "image/png")})
        assert retry.status_code == 200, retry.text
        assert photo_path.stat().st_mtime_ns == mtime
        assert _leftovers(photo_path.parent) == []

        # A corrupt replacement is rejected before the working file is touched.
        invalid = await client.patch(url, files={"photo": ("marker.png", b"not-an-image", "image/png")})
        assert invalid.status_code == 400
        assert photo_path.read_bytes() == new_photo
        async with factory() as session:
            content = await session.get(ARContent, content_id)
            assert content.marker_checksum == expected


@pytest.mark.asyncio
async def test_photo_replacement_restores_working_file_when_commit_fails(qa_env, monkeypatch):
    factory, _ = qa_env
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        created = await _create_content(client)
        content_id = created["id"]

    async with factory() as session:
        content = await session.get(ARContent, content_id)
        photo_path = Path(content.photo_path)
        original_checksum = content.marker_checksum
    original_bytes = photo_path.read_bytes()

    url = f"/api/companies/1/projects/1/ar-content/{content_id}/photo"
    new_photo = _png_bytes()

    original_commit = AsyncSession.commit

    async def failing_commit(self):
        raise RuntimeError("simulated commit failure")

    monkeypatch.setattr(AsyncSession, "commit", failing_commit)
    try:
        failing_transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=failing_transport, base_url="http://testserver") as client:
            response = await client.patch(url, files={"photo": ("marker.png", new_photo, "image/png")})
            assert response.status_code == 500
    finally:
        monkeypatch.setattr(AsyncSession, "commit", original_commit)

    assert photo_path.read_bytes() == original_bytes
    assert _leftovers(photo_path.parent) == []
    async with factory() as session:
        content = await session.get(ARContent, content_id)
        assert content.marker_checksum == original_checksum


@pytest.mark.asyncio
async def test_video_replacement_validation_idempotency_and_checksum(qa_env, monkeypatch):
    factory, _ = qa_env
    import app.api.routes.ar_content as ar_routes

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        created = await _create_content(client)
        content_id = created["id"]
        unique_id = created["unique_id"]
        async with factory() as session:
            content = await session.get(ARContent, content_id)
            video_id = content.active_video_id
            video_row = await session.get(Video, video_id)
            video_path = Path(video_row.video_path)
            assert video_row.checksum == hashlib.sha256(VIDEO).hexdigest()
        url = f"/api/companies/1/projects/1/ar-content/{content_id}/video"

        # Wrong extension and empty payloads never touch the working file.
        bad_ext = await client.patch(url, files={"video": ("clip.exe", b"MZ", "video/mp4")})
        assert bad_ext.status_code in (400, 422)
        empty = await client.patch(url, files={"video": ("video.mp4", b"", "video/mp4")})
        assert empty.status_code == 400
        assert video_path.read_bytes() == VIDEO

        # Repeating the exact same upload is a no-op.
        mtime = video_path.stat().st_mtime_ns
        same = await client.patch(url, files={"video": ("video.mp4", VIDEO, "video/mp4")})
        assert same.status_code == 200, same.text
        assert video_path.stat().st_mtime_ns == mtime
        assert _leftovers(video_path.parent) == []

        # Exercise a real byte-level replacement without needing a second mp4.
        async def fake_verify(staged):
            return {"duration": 2.0, "width": 640, "height": 360, "mime_type": "video/mp4"}

        monkeypatch.setattr(ar_routes, "verify_staged_video", fake_verify)
        new_video = b"different-video-payload"
        replaced = await client.patch(url, files={"video": ("video.mp4", new_video, "video/mp4")})
        assert replaced.status_code == 200, replaced.text
        assert video_path.read_bytes() == new_video
        assert _leftovers(video_path.parent) == []

        expected = hashlib.sha256(new_video).hexdigest()
        async with factory() as session:
            content = await session.get(ARContent, content_id)
            video_row = await session.get(Video, video_id)
            assert video_row.checksum == expected
            assert video_row.size_bytes == len(new_video)
            assert video_row.video_path == str(video_path)
            assert content.video_path == str(video_path)
            jobs = (await session.execute(
                select(MediaJob).where(MediaJob.video_id == video_id)
            )).scalars().all()
            assert any(job.status in ("pending", "processing") for job in jobs)

        manifest = await client.get(f"/api/viewer/ar/{unique_id}/manifest")
        assert manifest.status_code == 200, manifest.text
        payload = manifest.json()
        assert payload["video"]["video_checksum"] == expected
        assert payload["video"]["video_revision"] == expected


@pytest.mark.asyncio
async def test_parallel_extra_video_uploads_with_same_key_create_one_video(file_qa_env, monkeypatch):
    factory, _ = file_qa_env
    import app.api.routes.videos as video_routes

    async def fake_metadata(path):
        return {"duration": 1.0, "width": 320, "height": 240, "mime_type": "video/mp4"}

    async def no_transcode(*args, **kwargs):
        return None

    monkeypatch.setattr(video_routes, "get_video_metadata", fake_metadata)
    monkeypatch.setattr(video_routes, "transcode_video", no_transcode)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        created = await _create_content(client)
        content_id = created["id"]

    key = "parallel-upload-key-0123456789"
    url = f"/api/videos/ar-content/{content_id}/videos"

    async def upload_once():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.post(
                url,
                files={"videos": ("extra.mp4", VIDEO, "video/mp4")},
                headers={"Idempotency-Key": key},
            )

    responses = await asyncio.gather(upload_once(), upload_once())
    for response in responses:
        assert response.status_code == 200, response.text
    ids = {response.json()["videos"][0]["id"] for response in responses}
    assert len(ids) == 1

    async with factory() as session:
        videos = (await session.execute(
            select(Video).where(Video.ar_content_id == content_id)
        )).scalars().all()
        assert len(videos) == 2  # original + exactly one extra
        assert sum(1 for video in videos if video.upload_key == key) == 1
