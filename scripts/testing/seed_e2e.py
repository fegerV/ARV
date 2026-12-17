#!/usr/bin/env python3
"""Deterministic seed for the Admin v2 Playwright suite.

Creates the minimal QA fixture set the browser tests rely on:

* two tenants: ``V-Portal`` (company 1) and ``Other AR`` (company 2);
* one project per tenant: ``E2E QA`` (project 1) and ``Other Project`` (2);
* one AR content item per tenant with real photo/video/QR files on disk
  (content 1 in company 1, content 2 in company 2);
* users of every role: super admin, tenant admin, editor, reader and a
  company-less (orphan) admin.

The script is idempotent: running it again restores the same rows, IDs and
files. It writes directly to the configured database (SQLite by default) and
storage root, so it can run before or after the disposable admin server is
started.

Destructive Playwright scenarios create their own throw-away companies,
projects, content, videos and notifications through the API and never delete
these shared fixtures.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
os.chdir(REPO_ROOT)

# Mirror scripts/servers/run_admin_test_server.py so files written by the seed
# are served by the test server at /storage.
os.environ.setdefault("ENVIRONMENT", "testing")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./test_vertex_ar.db")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-development-min-32-chars-long")
os.environ.setdefault("ADMIN_EMAIL", "admin@vertexar.com")
os.environ.setdefault("ADMIN_DEFAULT_PASSWORD", "admin123")
os.environ.setdefault("ADMIN_V2_ENABLED", "true")
os.environ.setdefault("PUBLIC_URL", "http://localhost:8000")
_storage_root = Path(
    os.environ.get("ARV_E2E_STORAGE_ROOT") or (REPO_ROOT / "storage" / "content")
).resolve()
os.environ["STORAGE_BASE_PATH"] = str(_storage_root)
os.environ["LOCAL_STORAGE_PATH"] = str(_storage_root)
os.environ["MEDIA_ROOT"] = str(_storage_root)
os.environ["LOCAL_STORAGE_PUBLIC_URL"] = "http://127.0.0.1:8000/storage"

from sqlalchemy import select  # noqa: E402

from app.core.database import AsyncSessionLocal, engine  # noqa: E402
from app.core.security import get_password_hash, verify_password  # noqa: E402
from app.enums import CompanyStatus, ProjectStatus  # noqa: E402
from app.models.ar_content import ARContent  # noqa: E402
from app.models.company import Company  # noqa: E402
from app.models.project import Project  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.video import Video  # noqa: E402
from app.services.media_identity import fingerprint  # noqa: E402
from app.utils.ar_content import (  # noqa: E402
    build_ar_content_storage_path,
    build_public_url,
    generate_qr_code,
)

TEST_DATA = REPO_ROOT / "test_data"
PHOTO_SOURCE = TEST_DATA / "valid_test_image.png"
VIDEO_SOURCE = TEST_DATA / "test_video.mp4"

QA_PASSWORD = "Qa12345!"
ADMIN_PASSWORD = os.environ["ADMIN_DEFAULT_PASSWORD"]

COMPANIES = [
    {"id": 1, "name": "V-Portal", "slug": "vertex-ar"},
    {"id": 2, "name": "Other AR", "slug": "other-ar"},
]

PROJECTS = [
    {"id": 1, "company_id": 1, "name": "E2E QA"},
    {"id": 2, "company_id": 2, "name": "Other Project"},
]

USERS = [
    {
        "email": "admin@vertexar.com",
        "password": ADMIN_PASSWORD,
        "full_name": "V-Portal Admin",
        "role": "admin",
        "company_id": 1,
        "is_super_admin": True,
    },
    {
        "email": "editor1@vertexar.com",
        "password": QA_PASSWORD,
        "full_name": "QA Editor",
        "role": "editor",
        "company_id": 1,
        "is_super_admin": False,
    },
    {
        "email": "user1@vertexar.com",
        "password": QA_PASSWORD,
        "full_name": "QA Reader",
        "role": "user",
        "company_id": 1,
        "is_super_admin": False,
    },
    {
        "email": "admin2@otherar.test",
        "password": QA_PASSWORD,
        "full_name": "Other AR Admin",
        "role": "admin",
        "company_id": 2,
        "is_super_admin": False,
    },
    {
        "email": "orphan@vertexar.com",
        "password": QA_PASSWORD,
        "full_name": "QA Orphan Admin",
        "role": "admin",
        "company_id": None,
        "is_super_admin": False,
    },
]

CONTENTS = [
    {
        "id": 1,
        "company_id": 1,
        "project_id": 1,
        "unique_id": "11111111-1111-4111-8111-111111111111",
        "order_number": "QA-2026-0001",
        "customer_name": "QA Customer",
        "customer_phone": "+7 900 000-00-01",
        "video_filename": "test_video.mp4",
    },
    {
        "id": 2,
        "company_id": 2,
        "project_id": 2,
        "unique_id": "22222222-2222-4222-8222-222222222222",
        "order_number": "OTHER-2026-0002",
        "customer_name": "Other Customer",
        "customer_phone": "+7 900 000-00-02",
        "video_filename": "other_video.mp4",
    },
]


def _ensure_source_files() -> None:
    for source in (PHOTO_SOURCE, VIDEO_SOURCE):
        if not source.is_file():
            raise SystemExit(f"E2E seed: missing test fixture {source}")


async def _upsert_company(session, spec: dict) -> dict:
    company = await session.get(Company, spec["id"])
    if company is None:
        company = Company(id=spec["id"], name=spec["name"], slug=spec["slug"])
        session.add(company)
    company.name = spec["name"]
    company.slug = spec["slug"]
    company.status = CompanyStatus.ACTIVE.value
    company.storage_provider = "local"
    company.yandex_disk_token = None
    company.contact_email = os.environ.get("ADMIN_EMAIL", "admin@vertexar.com")
    await session.flush()
    return {"id": company.id, "name": company.name, "action": "upserted"}


async def _upsert_project(session, spec: dict) -> dict:
    project = await session.get(Project, spec["id"])
    if project is None:
        project = Project(
            id=spec["id"],
            company_id=spec["company_id"],
            name=spec["name"],
        )
        session.add(project)
    project.company_id = spec["company_id"]
    project.name = spec["name"]
    project.status = ProjectStatus.ACTIVE.value
    await session.flush()
    return {"id": project.id, "name": project.name, "company_id": project.company_id}


async def _upsert_user(session, spec: dict) -> dict:
    user = (
        await session.execute(select(User).where(User.email == spec["email"]))
    ).scalar_one_or_none()
    action = "updated"
    if user is None:
        user = User(email=spec["email"])
        session.add(user)
        action = "created"
    user.full_name = spec["full_name"]
    user.role = spec["role"]
    user.company_id = spec["company_id"]
    user.is_super_admin = spec["is_super_admin"]
    user.is_active = True
    user.login_attempts = 0
    user.locked_until = None
    if not user.hashed_password or not verify_password(spec["password"], user.hashed_password):
        user.hashed_password = get_password_hash(spec["password"])
    await session.flush()
    return {
        "id": user.id,
        "email": user.email,
        "role": user.role,
        "company_id": user.company_id,
        "action": action,
    }


async def _upsert_content(session, spec: dict) -> dict:
    company = await session.get(Company, spec["company_id"])
    project = await session.get(Project, spec["project_id"])
    if company is None or project is None:
        raise SystemExit("E2E seed: company/project must exist before content")

    storage_path = build_ar_content_storage_path(
        company_id=company.id,
        project_id=project.id,
        order_number=spec["order_number"],
        company_name=company.name,
        project_name=project.name,
    )
    storage_path.mkdir(parents=True, exist_ok=True)

    photo_path = storage_path / "photo.png"
    video_path = storage_path / "video.mp4"
    shutil.copyfile(PHOTO_SOURCE, photo_path)
    shutil.copyfile(VIDEO_SOURCE, video_path)

    photo_url = build_public_url(photo_path)
    video_url = build_public_url(video_path)
    qr_url = await generate_qr_code(
        spec["unique_id"],
        storage_path,
        order_number=spec["order_number"],
    )
    qr_path = storage_path / "qr_code.png"
    marker_checksum, marker_size = await asyncio.to_thread(fingerprint, photo_path)
    video_checksum, video_size = await asyncio.to_thread(fingerprint, video_path)

    content = await session.get(ARContent, spec["id"])
    if content is None:
        content = ARContent(id=spec["id"])
        session.add(content)

    content.company_id = company.id
    content.project_id = project.id
    content.unique_id = spec["unique_id"]
    content.order_number = spec["order_number"]
    content.creation_key = None
    content.customer_name = spec["customer_name"]
    content.customer_phone = spec["customer_phone"]
    content.customer_email = None
    content.duration_years = 30
    content.views_count = 0
    content.status = "ready"
    content.photo_path = str(photo_path)
    content.photo_url = photo_url
    content.video_path = str(video_path)
    content.video_url = video_url
    content.qr_code_path = str(qr_path)
    content.qr_code_url = qr_url
    content.marker_path = str(photo_path)
    content.marker_url = photo_url
    content.marker_status = "ready"
    content.marker_checksum = marker_checksum
    content.marker_size_bytes = marker_size
    content.thumbnail_url = None
    content.content_metadata = None
    await session.flush()

    video = None
    if content.active_video_id:
        candidate = await session.get(Video, content.active_video_id)
        if candidate is not None and candidate.ar_content_id == content.id:
            video = candidate
    if video is None:
        video = (
            await session.execute(
                select(Video)
                .where(Video.ar_content_id == content.id)
                .order_by(Video.id)
            )
        ).scalars().first()
    if video is None:
        video = Video(ar_content_id=content.id)
        session.add(video)

    video.filename = spec["video_filename"]
    video.video_path = str(video_path)
    video.video_url = video_url
    video.thumbnail_path = None
    video.preview_url = None
    video.mime_type = "video/mp4"
    video.size_bytes = video_size
    video.checksum = video_checksum
    video.upload_key = None
    video.status = "ready"
    video.is_active = True
    video.is_default = True
    video.rotation_type = "none"
    video.rotation_order = 0
    await session.flush()

    content.active_video_id = video.id
    await session.flush()
    return {
        "id": content.id,
        "company_id": content.company_id,
        "project_id": content.project_id,
        "unique_id": str(content.unique_id),
        "order_number": content.order_number,
        "video_id": video.id,
        "storage_path": str(storage_path),
    }


async def seed() -> dict:
    _ensure_source_files()
    _storage_root.mkdir(parents=True, exist_ok=True)
    async with AsyncSessionLocal() as session:
        companies = [await _upsert_company(session, spec) for spec in COMPANIES]
        projects = [await _upsert_project(session, spec) for spec in PROJECTS]
        users = [await _upsert_user(session, spec) for spec in USERS]
        contents = [await _upsert_content(session, spec) for spec in CONTENTS]
        await session.commit()
    return {
        "database": os.environ["DATABASE_URL"],
        "storage_root": str(_storage_root),
        "companies": companies,
        "projects": projects,
        "users": users,
        "contents": contents,
    }


async def _main() -> None:
    try:
        report = await seed()
    finally:
        await engine.dispose()
    print("E2E seed ready: " + json.dumps(report, ensure_ascii=False, default=str))


if __name__ == "__main__":
    asyncio.run(_main())
