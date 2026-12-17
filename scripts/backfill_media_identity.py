"""Explicit bounded media hash backfill; never runs during server startup.

Run with the intended environment: python -m scripts.backfill_media_identity
Remote files require --include-yandex; each invocation processes at most --limit
rows whose identity was computed.

Damaged or missing files are reported and skipped. They do not consume the
--limit budget and are not retried in a loop: the scan advances past them to
later healthy rows, while their hash stays NULL so a future run can pick them
up once the file is restored. Each run prints a report with processed,
updated, skipped and error counts plus one line per skipped/error row.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from dataclasses import dataclass, field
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

SCAN_BATCH_SIZE = 100


@dataclass
class BackfillIssue:
    table: str
    id: int
    path: str
    reason: str
    detail: str | None = None

    def to_dict(self) -> dict:
        return {
            "table": self.table,
            "id": self.id,
            "path": self.path,
            "reason": self.reason,
            "detail": self.detail,
        }


@dataclass
class BackfillReport:
    """Outcome of one bounded backfill invocation."""

    processed: int = 0
    updated: int = 0
    skipped: int = 0
    errors: int = 0
    issues: list[BackfillIssue] = field(default_factory=list)

    def skip(self, table: str, row_id: int, path: str, reason: str, detail: str | None = None) -> None:
        self.skipped += 1
        self.issues.append(BackfillIssue(table, row_id, path, reason, detail))

    def error(self, table: str, row_id: int, path: str, reason: str, detail: str | None = None) -> None:
        self.errors += 1
        self.issues.append(BackfillIssue(table, row_id, path, reason, detail))

    def to_dict(self) -> dict:
        return {
            "processed": self.processed,
            "updated": self.updated,
            "skipped": self.skipped,
            "errors": self.errors,
            "issues": [issue.to_dict() for issue in self.issues],
        }


async def _resolve_local_path(path: str) -> Path:
    local = Path(path)
    if not local.is_absolute() and not local.is_file():
        local = Path(settings.STORAGE_BASE_PATH) / local
    return local


async def _backfill_row(
    db,
    report: BackfillReport,
    *,
    model,
    path_col,
    hash_col,
    size_col,
    row,
    include_yandex: bool,
) -> None:
    table = model.__tablename__
    row_id = row.id
    path = str(getattr(row, path_col.key))
    if not path.strip():
        report.skip(table, row_id, path, "empty_path")
        return

    content = row if model is ARContent else await db.get(ARContent, row.ar_content_id)
    if content is None:
        report.skip(table, row_id, path, "orphan_row", f"ar_content_id={row.ar_content_id}")
        return

    unique_id, company_id = content.unique_id, content.company_id
    try:
        with tempfile.TemporaryDirectory(prefix="arv-media-hash-") as directory:
            if path.startswith("yadisk://"):
                if not include_yandex:
                    report.skip(table, row_id, path, "remote_not_requested")
                    return
                company = await db.get(Company, company_id)
                if company is None:
                    report.skip(table, row_id, path, "company_missing", f"company_id={company_id}")
                    return
                provider = await get_provider_for_company(company)
                local = Path(directory) / "media"
                if not await provider.get_file(path.removeprefix("yadisk://"), str(local)):
                    report.skip(table, row_id, path, "remote_unavailable")
                    return
            else:
                local = await _resolve_local_path(path)
                if not local.is_file():
                    report.skip(table, row_id, path, "missing_file", f"resolved={local}")
                    return
            checksum, size = await asyncio.to_thread(fingerprint, local)

        # Do not overwrite a concurrent upload's identity.
        result = await db.execute(
            update(model)
            .where(model.id == row_id, hash_col.is_(None), path_col == path)
            .values({hash_col.key: checksum, size_col.key: size})
        )
        await db.commit()
        report.processed += 1
        if result.rowcount:
            report.updated += 1
            await invalidate_manifest(unique_id)
    except (OSError, ValueError) as exc:
        await db.rollback()
        report.skip(table, row_id, path, "unreadable", str(exc))
    except Exception as exc:  # noqa: BLE001 - one bad row must not abort the batch
        await db.rollback()
        report.error(table, row_id, path, "processing_error", f"{type(exc).__name__}: {exc}")


async def backfill(limit: int, include_yandex: bool) -> BackfillReport:
    """Hash at most ``limit`` media rows, scanning past damaged/missing ones."""
    report = BackfillReport()
    async with AsyncSessionLocal() as db:
        for model, path_col, hash_col, size_col in (
            (ARContent, ARContent.marker_path, ARContent.marker_checksum, ARContent.marker_size_bytes),
            (Video, Video.video_path, Video.checksum, Video.size_bytes),
        ):
            last_id = 0
            while report.processed < limit:
                statement = (
                    select(model)
                    .where(hash_col.is_(None), path_col.is_not(None), model.id > last_id)
                    .order_by(model.id)
                    .limit(SCAN_BATCH_SIZE)
                )
                if not include_yandex:
                    statement = statement.where(~path_col.like("yadisk://%"))
                rows = (await db.execute(statement)).scalars().all()
                if not rows:
                    break
                for row in rows:
                    if report.processed >= limit:
                        break
                    last_id = row.id
                    await _backfill_row(
                        db,
                        report,
                        model=model,
                        path_col=path_col,
                        hash_col=hash_col,
                        size_col=size_col,
                        row=row,
                        include_yandex=include_yandex,
                    )
    return report


def format_report(report: BackfillReport) -> str:
    lines = [
        f"Processed {report.processed} media identities: "
        f"updated {report.updated}, skipped {report.skipped}, errors {report.errors}"
    ]
    for issue in report.issues:
        detail = f" ({issue.detail})" if issue.detail else ""
        lines.append(
            f"  {issue.reason}: {issue.table} id={issue.id} path={issue.path}{detail}"
        )
    lines.append("Report: " + json.dumps(report.to_dict(), ensure_ascii=False, default=str))
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--include-yandex", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")
    result = asyncio.run(backfill(args.limit, args.include_yandex))
    print(format_report(result))
