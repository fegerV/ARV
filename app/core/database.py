"""Database configuration and session management."""

import asyncio
from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import declarative_base
from sqlalchemy.pool import NullPool
from sqlalchemy.exc import OperationalError
from typing import AsyncGenerator
from app.core.config import settings
import logging

logger = logging.getLogger(__name__)

# Retry config for SQLite "database is locked" during reload
SEED_DEFAULTS_RETRY_COUNT = 3
SEED_DEFAULTS_RETRY_DELAY_SEC = 0.4

def _is_sqlite_url(database_url: str) -> bool:
    """Return True if the database URL points to SQLite."""
    return database_url.startswith("sqlite")


def _build_engine():
    """Create async SQLAlchemy engine with safe defaults."""
    if settings.DEBUG or not settings.is_production or _is_sqlite_url(settings.DATABASE_URL):
        pool_options = {"poolclass": NullPool}
    else:
        pool_options = {
            "pool_size": settings.DB_POOL_SIZE,
            "max_overflow": settings.DB_MAX_OVERFLOW,
            "pool_pre_ping": True,
            "pool_recycle": 1800,   # recycle stale connections every 30 min
            "pool_timeout": 30,     # fail fast if pool exhausted (seconds)
        }

    return create_async_engine(
        settings.DATABASE_URL,
        echo=settings.DB_ECHO,
        connect_args={},
        **pool_options,
    )


# Create async engine with connection pooling
engine = _build_engine()

# Create async session factory
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

# Naming convention for constraints — ensures deterministic names for Alembic
# migrations (especially critical for downgrade operations).
_naming_convention = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# Base class for SQLAlchemy models
Base = declarative_base(metadata=MetaData(naming_convention=_naming_convention))


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Dependency to get async database session.

    Yields:
        AsyncSession: Database session
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            logger.exception("database_session_failed")
            await session.rollback()
            raise
        # Явный session.close() не вызываем: при выходе из async with
        # сессия закрывается контекстным менеджером; иначе возможен
        # IllegalStateChangeError при одновременном _connection_for_bind().


def init_db_sync() -> None:
    """Initialize database by running Alembic migrations"""
    from alembic.config import Config
    from alembic import command

    try:
        # Create alembic config
        alembic_cfg = Config("alembic.ini")
        
        # Set the script location to the alembic directory
        alembic_cfg.set_main_option("script_location", "alembic")
        
        # Set the database URL
        from app.core.config import settings
        alembic_cfg.set_main_option("sqlalchemy.url", settings.DATABASE_URL)
        
        # Run migrations to upgrade to the latest version
        command.upgrade(alembic_cfg, "head")
        logger.info("Database migrations applied successfully")
    except Exception as e:
        logger.error(f"Error applying database migrations: {e}")
        # Don't raise the exception to allow the application to start
        # The database might be initialized later or manually
        import traceback
        traceback.print_exc()


async def init_db() -> None:
    """Initialize database - but skip migrations since they're handled separately"""
    logger.info("Database initialized (migrations handled separately)")


def _is_sqlite_locked_error(exc: Exception) -> bool:
    """True if error is SQLite 'database is locked' / 'database is busy'."""
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


async def seed_defaults() -> None:
    """Seed default storage connection and company if missing.
    Retries on SQLite 'database is locked' (e.g. during uvicorn --reload).
    """
    from pathlib import Path

    from sqlalchemy import select, text, update
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    from sqlalchemy.exc import IntegrityError

    from app.models.company import Company
    from app.models.storage import StorageConnection
    from app.models.user import User
    from app.core.security import get_password_hash
    from app.enums import CompanyStatus

    for attempt in range(SEED_DEFAULTS_RETRY_COUNT):
        try:
            async with AsyncSessionLocal() as session:
                # One transaction, conditional inserts only. Several Gunicorn
                # workers may run this concurrently: DO NOTHING keeps whichever
                # row was inserted first and never overwrites operator data.
                async with session.begin():
                    dialect = session.bind.dialect.name if session.bind is not None else "sqlite"
                    if dialect == "postgresql":
                        await session.execute(
                            text("SELECT pg_advisory_xact_lock(hashtext('arv_seed_defaults'))")
                        )
                    inserter = pg_insert if dialect == "postgresql" else sqlite_insert

                    Path(settings.STORAGE_BASE_PATH).mkdir(parents=True, exist_ok=True)

                    admin_values = dict(
                        email=settings.ADMIN_EMAIL,
                        hashed_password=get_password_hash(settings.ADMIN_DEFAULT_PASSWORD),
                        full_name="V-Portal Admin",
                        role="admin",
                        is_active=True,
                        is_super_admin=True,
                    )
                    await session.execute(
                        inserter(User).values(**admin_values).on_conflict_do_nothing(
                            index_elements=["email"]
                        )
                    )
                    admin_id = (await session.execute(
                        select(User.id).where(User.email == settings.ADMIN_EMAIL)
                    )).scalar_one()

                    await session.execute(
                        inserter(StorageConnection).values(
                            name="Local Storage",
                            provider="local_disk",
                            base_path=str(Path(settings.STORAGE_BASE_PATH)),
                            is_active=True,
                            is_default=True,
                        ).on_conflict_do_nothing(index_elements=["name"])
                    )

                    await session.execute(
                        inserter(Company).values(
                            name="V-Portal",
                            slug="vertex-ar",
                            contact_email=settings.ADMIN_EMAIL,
                            status=CompanyStatus.ACTIVE,
                        ).on_conflict_do_nothing(index_elements=["slug"])
                    )
                    company_id = (await session.execute(
                        select(Company.id).where(Company.slug == "vertex-ar")
                    )).scalar_one()

                    # Fill only a missing assignment; never reset a password,
                    # role, company name or storage path chosen by an operator.
                    await session.execute(
                        update(User)
                        .where(User.id == admin_id, User.company_id.is_(None))
                        .values(company_id=company_id)
                    )
            logger.info("defaults_seeded")
            return
        except (OperationalError, IntegrityError) as exc:
            retriable = isinstance(exc, IntegrityError) or _is_sqlite_locked_error(exc)
            if retriable and attempt < SEED_DEFAULTS_RETRY_COUNT - 1:
                logger.debug("seed_defaults_retry", attempt=attempt + 1, error=str(exc))
                await asyncio.sleep(SEED_DEFAULTS_RETRY_DELAY_SEC)
            else:
                raise
