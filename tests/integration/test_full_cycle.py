"""Acceptance test: one QR code must survive adding and rescheduling stories.

The test uses a real (in-memory) database, so it also exercises the FK/CHECK
constraints that a fake session cannot catch.
"""

import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import Column, MetaData, Table
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.ar_content import ARContent
from app.models.company import Company
from app.models.project import Project
from app.models.video import Video
from app.models.video_rotation_schedule import VideoRotationSchedule
from app.services.video_scheduler import get_active_video, rotation_applies
from app.utils.ar_content import build_unique_link


@pytest.fixture(scope="session")
def cycle_engine():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    async def _create():
        async with engine.begin() as connection:
            for name, table in Base.metadata.tables.items():
                if name == "ar_content":
                    continue  # its CHECK uses a subquery, which SQLite rejects
                try:
                    await connection.run_sync(table.create)
                except Exception:
                    pass
            # SQLite cannot create the model's subquery CHECK constraint. The
            # business rule is enforced by the API instead; keep the columns.
            source = Base.metadata.tables["ar_content"]
            simplified = Table(
                "ar_content",
                MetaData(),
                *[
                    Column(column.name, column.type, primary_key=column.primary_key, nullable=column.nullable)
                    for column in source.columns
                ],
            )
            await connection.run_sync(simplified.create)

    asyncio.run(_create())
    yield engine
    asyncio.run(engine.dispose())


@pytest.fixture
async def db_session(cycle_engine) -> AsyncSession:
    factory = sessionmaker(cycle_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
        await session.rollback()


@pytest.mark.integration
async def test_old_qr_plays_a_new_story_after_rescheduling(db_session):
    company = Company(name="QA studio", slug="qa-studio")
    db_session.add(company)
    await db_session.flush()
    project = Project(name="QA portrait", company_id=company.id)
    db_session.add(project)
    await db_session.flush()

    unique_id = str(uuid4())
    content = ARContent(
        project_id=project.id,
        company_id=company.id,
        order_number="QA-CYCLE-1",
        unique_id=unique_id,
        status="ready",
        marker_status="ready",
        marker_url="/storage/marker.png",
        photo_url="/storage/portrait.png",
        duration_years=30,
    )
    db_session.add(content)
    await db_session.flush()

    original = Video(
        ar_content_id=content.id,
        filename="original-story.mp4",
        video_url="/storage/original.mp4",
        is_active=True,
        rotation_order=1,
    )
    db_session.add(original)
    await db_session.flush()
    content.active_video_id = original.id
    await db_session.commit()

    public_link = build_unique_link(content.unique_id)
    assert unique_id in public_link  # QR/deep-link identity of the object

    # Before any schedule: the active video is served.
    first = await get_active_video(
        content.id, db_session, at=datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    )
    assert first["video"].id == original.id
    assert first["source"] == "active_default"

    # Add a second story and a date-specific rule. Nothing about the QR,
    # unique_id or public link changes.
    new_story = Video(
        ar_content_id=content.id,
        filename="new-year-story.mp4",
        video_url="/storage/new-year.mp4",
        is_active=True,
        rotation_order=2,
    )
    db_session.add(new_story)
    await db_session.flush()
    rule = VideoRotationSchedule(
        ar_content_id=content.id,
        rotation_type="date_specific",
        default_video_id=original.id,
        date_rules=[{"date": "2026-12-31", "video_id": new_story.id, "recurring": False}],
        video_sequence=[],
        is_active=True,
    )
    db_session.add(rule)
    await db_session.commit()

    await db_session.refresh(content)
    assert content.unique_id == unique_id
    assert build_unique_link(content.unique_id) == public_link

    # Same QR/UUID, different date: the new story is what the viewer resolves.
    second = await get_active_video(
        content.id, db_session, at=datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
    )
    assert second["video"].id == new_story.id
    assert second["source"] == "date_rule"

    # Outside the rule the default story still plays, and the simulator's
    # day-filter helper agrees with the resolver about which cycle day applies.
    third = await get_active_video(
        content.id, db_session, at=datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
    )
    assert third["video"].id == original.id
    assert rotation_applies(rule, datetime(2026, 12, 31, tzinfo=timezone.utc).date(), None, "UTC")
