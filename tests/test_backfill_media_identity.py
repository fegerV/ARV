"""Backfill must make progress past damaged/missing files and report them."""

import asyncio

import pytest
from sqlalchemy import Column, MetaData, Table, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import Base
from app.models.ar_content import ARContent
from app.models.company import Company
from app.models.project import Project
from app.models.video import Video
from scripts import backfill_media_identity as bf


@pytest.fixture
def backfill_env(tmp_path, monkeypatch):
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
    monkeypatch.setattr(bf, "AsyncSessionLocal", factory)

    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(bf, "invalidate_manifest", _noop)
    yield factory, tmp_path
    asyncio.run(engine.dispose())


@pytest.fixture
def seeded(backfill_env):
    factory, tmp_path = backfill_env
    good_photo = tmp_path / "good.png"
    good_photo.write_bytes(b"good-image-bytes")
    good_video = tmp_path / "good.mp4"
    good_video.write_bytes(b"good-video-bytes")
    boom_photo = tmp_path / "boom.png"
    boom_photo.write_bytes(b"boom-image-bytes")

    async def _seed():
        async with factory() as session:
            session.add(Company(id=1, name="QA", slug="qa"))
            session.add(Project(id=1, name="QA project", company_id=1))
            session.add(ARContent(
                id=1, company_id=1, project_id=1, unique_id="u-1",
                order_number="O-1", marker_path=str(tmp_path / "missing.png"),
            ))
            session.add(ARContent(
                id=2, company_id=1, project_id=1, unique_id="u-2",
                order_number="O-2", marker_path=str(good_photo),
            ))
            session.add(ARContent(
                id=3, company_id=1, project_id=1, unique_id="u-3",
                order_number="O-3", marker_path=str(tmp_path),  # directory, not a file
            ))
            session.add(ARContent(
                id=4, company_id=1, project_id=1, unique_id="u-4",
                order_number="O-4", marker_path=str(boom_photo),
            ))
            session.add(ARContent(
                id=5, company_id=1, project_id=1, unique_id="u-5",
                order_number="O-5", marker_path="yadisk://qa/project/O-5/photo.png",
            ))
            session.add(Video(
                id=1, ar_content_id=2, filename="good.mp4", video_path=str(good_video),
            ))
            session.add(Video(
                id=2, ar_content_id=2, filename="missing.mp4",
                video_path=str(tmp_path / "missing.mp4"),
            ))
            await session.commit()

    asyncio.run(_seed())
    return factory, tmp_path


@pytest.mark.asyncio
async def test_backfill_skips_broken_rows_without_blocking_healthy_ones(seeded):
    factory, tmp_path = seeded

    first = await bf.backfill(limit=5, include_yandex=False)
    assert first.processed == 3  # content 2, content 4 and video 1
    assert first.updated == 3
    assert first.errors == 0
    # content 1 (missing), content 3 (directory), video 2 (missing) are reported;
    # yadisk row 5 is excluded by SQL because --include-yandex was not requested.
    reasons = {(issue.table, issue.id): issue.reason for issue in first.issues}
    assert reasons[("ar_content", 1)] == "missing_file"
    assert reasons[("ar_content", 3)] == "missing_file"
    assert reasons[("videos", 2)] == "missing_file"
    assert ("ar_content", 5) not in reasons
    assert first.skipped == 3

    async with factory() as session:
        content = await session.get(ARContent, 2)
        assert content.marker_checksum is not None
        assert content.marker_size_bytes == len(b"good-image-bytes")
        video = await session.get(Video, 1)
        assert video.checksum is not None
        assert video.size_bytes == len(b"good-video-bytes")
        # Broken rows keep NULL so a later run can pick them up after repair.
        assert (await session.get(ARContent, 1)).marker_checksum is None
        assert (await session.get(ARContent, 3)).marker_checksum is None
        assert (await session.get(Video, 2)).checksum is None
        assert (await session.get(ARContent, 5)).marker_checksum is None

    # A second run does not get stuck on the same broken rows: no healthy rows
    # remain, it finishes and reports them again.
    second = await bf.backfill(limit=5, include_yandex=False)
    assert second.processed == 0
    assert second.updated == 0
    assert second.skipped == 3
    assert second.errors == 0

    # Once a skipped file is restored, a later bounded run backfills it.
    (tmp_path / "missing.png").write_bytes(b"restored-image")
    third = await bf.backfill(limit=1, include_yandex=False)
    assert third.processed == 1
    assert third.updated == 1
    assert third.skipped == 0

    async with factory() as session:
        repaired = await session.get(ARContent, 1)
        assert repaired.marker_checksum is not None
        assert repaired.marker_size_bytes == len(b"restored-image")


@pytest.mark.asyncio
async def test_backfill_reports_unexpected_errors_and_continues(seeded, monkeypatch):
    factory, tmp_path = seeded
    real_fingerprint = bf.fingerprint

    def flaky_fingerprint(path):
        if str(path).endswith("boom.png"):
            raise RuntimeError("simulated failure")
        return real_fingerprint(path)

    monkeypatch.setattr(bf, "fingerprint", flaky_fingerprint)
    report = await bf.backfill(limit=5, include_yandex=False)

    assert report.errors == 1
    assert report.processed == 2
    assert report.updated == 2
    error_issue = next(issue for issue in report.issues if issue.reason == "processing_error")
    assert error_issue.table == "ar_content" and error_issue.id == 4
    assert "simulated failure" in (error_issue.detail or "")

    async with factory() as session:
        assert (await session.get(ARContent, 4)).marker_checksum is None
        assert (await session.get(ARContent, 2)).marker_checksum is not None

    rendered = bf.format_report(report)
    assert "skipped" in rendered and "errors 1" in rendered
    assert "processing_error: ar_content id=4" in rendered


@pytest.mark.asyncio
async def test_backfill_report_serialises_counts(seeded):
    report = await bf.backfill(limit=5, include_yandex=False)
    payload = report.to_dict()
    assert payload["processed"] == 3
    assert payload["updated"] == 3
    assert payload["skipped"] == 3
    assert payload["errors"] == 0
    assert len(payload["issues"]) == 3
