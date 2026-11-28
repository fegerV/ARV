"""Concurrent/idempotent startup seeding."""

import asyncio
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core import database
from app.models.company import Company
from app.models.storage import StorageConnection
from app.models.user import User


@pytest.fixture
async def seed_env(tmp_path, monkeypatch):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'seed.db'}",
        connect_args={"check_same_thread": False},
    )
    from sqlalchemy import Column, MetaData, Table

    async with engine.begin() as connection:
        for name, table in database.Base.metadata.tables.items():
            if name == "ar_content":
                continue  # SQLite rejects the model's subquery CHECK constraint
            try:
                await connection.run_sync(table.create)
            except Exception:
                pass
        source = database.Base.metadata.tables["ar_content"]
        simplified = Table(
            "ar_content",
            MetaData(),
            *[Column(c.name, c.type, primary_key=c.primary_key, nullable=c.nullable) for c in source.columns],
        )
        await connection.run_sync(simplified.create)

    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database, "AsyncSessionLocal", factory)
    monkeypatch.setattr(
        database.settings,
        "ADMIN_EMAIL",
        "admin@vertexar.com",
    )
    monkeypatch.setattr(database.settings, "ADMIN_DEFAULT_PASSWORD", "admin123")
    monkeypatch.setattr(database.settings, "STORAGE_BASE_PATH", str(tmp_path / "storage"))
    yield factory, engine
    await engine.dispose()


@pytest.mark.asyncio
async def test_concurrent_seed_is_idempotent(seed_env):
    factory, _engine = seed_env

    results = await asyncio.gather(*(database.seed_defaults() for _ in range(5)))
    assert results == [None] * 5

    async with factory() as session:
        users = (await session.execute(select(func.count()).select_from(User))).scalar()
        companies = (await session.execute(select(func.count()).select_from(Company))).scalar()
        storages = (await session.execute(select(func.count()).select_from(StorageConnection))).scalar()
    assert users == 1
    assert companies == 1
    assert storages == 1


@pytest.mark.asyncio
async def test_seed_does_not_overwrite_existing_password_or_settings(seed_env):
    factory, _engine = seed_env
    from app.core.security import get_password_hash
    from app.enums import CompanyStatus

    async with factory() as session:
        session.add(User(
            email="admin@vertexar.com",
            hashed_password=get_password_hash("operator-chosen-password"),
            full_name="Operator",
            role="admin",
            is_active=True,
            is_super_admin=True,
        ))
        session.add(StorageConnection(
            name="Local Storage", provider="local_disk",
            base_path="/custom/operator/path", is_active=True, is_default=True,
        ))
        session.add(Company(
            name="Operator Studio", slug="operator-studio", status=CompanyStatus.ACTIVE,
        ))
        await session.commit()

    original_hash = None
    async with factory() as session:
        user = (await session.execute(
            select(User).where(User.email == "admin@vertexar.com")
        )).scalar_one()
        original_hash = user.hashed_password

    await database.seed_defaults()
    await database.seed_defaults()

    async with factory() as session:
        user = (await session.execute(
            select(User).where(User.email == "admin@vertexar.com")
        )).scalar_one()
        storage = (await session.execute(
            select(StorageConnection).where(StorageConnection.name == "Local Storage")
        )).scalar_one()
        company = (await session.execute(
            select(Company).where(Company.slug == "operator-studio")
        )).scalar_one()
    assert user.hashed_password == original_hash
    assert storage.base_path == "/custom/operator/path"
    assert company.name == "Operator Studio"


@pytest.mark.asyncio
async def test_seed_creates_missing_company_and_links_admin(seed_env):
    factory, _engine = seed_env
    async with factory() as session:
        session.add(User(
            email="admin@vertexar.com",
            hashed_password="sentinel",
            full_name="Operator",
            role="admin",
            is_active=True,
            is_super_admin=True,
        ))
        await session.commit()

    await database.seed_defaults()

    async with factory() as session:
        user = (await session.execute(
            select(User).where(User.email == "admin@vertexar.com")
        )).scalar_one()
        company = (await session.execute(
            select(Company).where(Company.slug == "vertex-ar")
        )).scalar_one()
        assert user.company_id == company.id
