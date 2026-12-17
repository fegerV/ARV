"""Compute media identity at ingestion/backfill, never on manifest reads."""

import hashlib
from pathlib import Path


def fingerprint(path: str | Path) -> tuple[str, int]:
    path = Path(path)
    before = path.stat()
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or size != after.st_size:
        raise OSError("Media changed while computing identity; retry after upload finishes")
    return digest.hexdigest(), size
