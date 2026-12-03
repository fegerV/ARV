"""Explicit bounded media hash backfill; never runs during server startup.

Run with the intended environment: python -m scripts.backfill_media_identity
Remote files require --include-yandex; each invocation processes at most --limit.
"""
import argparse
import asyncio
import tempfile
from pathlib import Path

from sqlalchemy import select, update

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.storage_providers import get_provider_for_company
from app.models.ar_content import ARContent
from app.models.company import Company
from app.models.video import Video
from app.services.manifest_cache import invalidate_manifest
from app.services.media_identity import fingerprint


async def backfill(limit: int, include_yandex: bool) -> int:
    changed = 0
    examined = 0
    async with AsyncSessionLocal() as db:
        for model, path_col, hash_col, size_col in (
            (ARContent, ARContent.marker_path, ARContent.marker_checksum, ARContent.marker_size_bytes),
            (Video, Video.video_path, Video.checksum, Video.size_bytes),
        ):
            statement = select(model).where(hash_col.is_(None), path_col.is_not(None)).order_by(model.id).limit(limit - examined)
            if not include_yandex:
                statement = statement.where(~path_col.like("yadisk://%"))
            rows = (await db.execute(statement)).scalars().all()
            for row in rows:
                examined += 1
                path = getattr(row, path_col.key)
                content = row if model is ARContent else await db.get(ARContent, row.ar_content_id)
                unique_id, company_id, row_id = content.unique_id, content.company_id, row.id
                try:
                    with tempfile.TemporaryDirectory(prefix="arv-media-hash-") as directory:
                        if path.startswith("yadisk://"):
                            company = await db.get(Company, company_id)
                            provider = await get_provider_for_company(company)
                            local = Path(directory) / "media"
                            if not await provider.get_file(path.removeprefix("yadisk://"), str(local)):
                                continue
                        else:
                            local = Path(path)
                            if not local.is_absolute() and not local.is_file():
                                local = Path(settings.STORAGE_BASE_PATH) / local
                        checksum, size = await asyncio.to_thread(fingerprint, local)
                    # Do not overwrite a concurrent upload's identity.
                    result = await db.execute(update(model).where(
                        model.id == row_id, hash_col.is_(None), path_col == path,
                    ).values({hash_col.key: checksum, size_col.key: size}))
                    await db.commit()
                    if result.rowcount:
                        changed += 1
                        await invalidate_manifest(unique_id)
                except (OSError, ValueError):
                    await db.rollback()
                    print(f"Skipped unreadable {model.__tablename__} id={row_id}")
            if examined >= limit:
                break
    return changed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--include-yandex", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")
    print(f"Updated {asyncio.run(backfill(args.limit, args.include_yandex))} media identities")
