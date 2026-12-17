"""HMAC-signed URLs for media serving.

Two independent families of URLs are signed with the same server-side secret
(``MEDIA_URL_SECRET``, falling back to ``SECRET_KEY``):

* ``/api/storage/yd-file`` — Yandex Disk streaming proxy.  The signature
  covers ``(path, company_id, exp)``.
* ``/storage/<relative path>`` — local tenant media.  The signature covers
  ``(relative path, exp)`` so a signed URL for one file cannot be replayed
  for another file or another tenant.  URLs are generated on demand for
  public viewer pages / manifests and admin pages; unsigned legacy links are
  rejected by both the FastAPI route and Nginx.

The public AR viewer (QR codes) and the mobile app have no login, so the
signature is the authorization token.  Signatures are deterministic within an
expiry bucket, which keeps manifest ETags and Android's manifest cache stable.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from urllib.parse import quote, unquote, urlencode, urlsplit, urlunsplit

from app.core.config import get_settings

# QR codes are long-lived, so signatures need a generous TTL by default.
DEFAULT_TTL_SECONDS = 60 * 60 * 24 * 30  # 30 days
# Local media URLs stay byte-identical for this long so ETags/caches are stable.
DEFAULT_EXPIRY_BUCKET_SECONDS = 60 * 60  # 1 hour

MEDIA_PATH_PREFIX = "/storage/"
MEDIA_URL_FIELDS = (
    "photo_url",
    "video_url",
    "thumbnail_url",
    "qr_code_url",
    "marker_url",
    "preview_url",
    "marker_image_url",
    "image_url",
)


def _signature(path: str, company_id: int, exp: int) -> str:
    """Return the hex HMAC-SHA256 signature for a media reference."""
    settings = get_settings()
    message = f"{int(company_id)}:{path}:{int(exp)}".encode()
    return hmac.new(
        settings.media_url_secret.encode(), message, hashlib.sha256
    ).hexdigest()


def build_yd_file_url(
    path: str,
    company_id: int,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> str:
    """Build a signed proxy URL for a Yandex Disk file."""
    exp = int(time.time()) + int(ttl_seconds)
    sig = _signature(path, company_id, exp)
    qs = urlencode(
        {"path": path, "company_id": int(company_id), "exp": exp, "sig": sig}
    )
    return f"/api/storage/yd-file?{qs}"


def verify_yd_file_signature(
    path: str,
    company_id: int,
    exp: int | str | None,
    sig: str | None,
) -> bool:
    """Return True when *sig* is a valid, unexpired signature for the reference."""
    if not sig or exp is None:
        return False
    try:
        exp_int = int(exp)
    except (TypeError, ValueError):
        return False
    if exp_int < int(time.time()):
        return False
    expected = _signature(path, company_id, exp_int)
    return hmac.compare_digest(expected, sig)


# ── Local storage media signatures ──────────────────────────────────────


def normalize_storage_path(path: str) -> str:
    """Normalise a storage-relative path or raise ``ValueError``.

    Rejects empty paths, traversal segments (``..``), backslashes and empty
    segments so the signed path and the path used to open a file are identical.
    """
    raw = str(path or "").replace("\\", "/").strip()
    while raw.startswith("/"):
        raw = raw[1:]
    if not raw:
        raise ValueError("empty storage path")
    parts = raw.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("invalid storage path")
    return "/".join(parts)


def _storage_signature(relative_path: str, exp: int) -> str:
    """HMAC-SHA256 over ``(storage path, expiry)``."""
    settings = get_settings()
    message = f"storage:{relative_path}:{int(exp)}".encode()
    return hmac.new(
        settings.media_url_secret.encode(), message, hashlib.sha256
    ).hexdigest()


def _media_expiry(ttl_seconds: int | None = None) -> int:
    """Return an expiry timestamp stable inside the current expiry bucket."""
    settings = get_settings()
    default_ttl = getattr(settings, "MEDIA_URL_TTL_SECONDS", DEFAULT_TTL_SECONDS)
    ttl = int(default_ttl if ttl_seconds is None else ttl_seconds)
    bucket = int(
        getattr(settings, "MEDIA_URL_EXPIRY_BUCKET_SECONDS", DEFAULT_EXPIRY_BUCKET_SECONDS)
        or 1
    )
    if bucket < 1:
        bucket = 1
    now = int(time.time())
    # Stable for the whole bucket and never shorter than ``ttl`` seconds.
    return ((now // bucket) + 1) * bucket + ttl


def build_signed_storage_url(
    relative_path: str,
    ttl_seconds: int | None = None,
) -> str:
    """Build a signed URL for a file under the local storage root."""
    rel = normalize_storage_path(relative_path)
    exp = _media_expiry(ttl_seconds)
    sig = _storage_signature(rel, exp)
    qs = urlencode({"exp": exp, "sig": sig})
    return f"{MEDIA_PATH_PREFIX}{quote(rel, safe='/')}?{qs}"


def verify_storage_signature(
    relative_path: str,
    exp: int | str | None,
    sig: str | None,
) -> bool:
    """Return True when *sig* is a valid, unexpired signature for the path."""
    if not sig or exp is None:
        return False
    try:
        rel = normalize_storage_path(relative_path)
        exp_int = int(exp)
    except (TypeError, ValueError):
        return False
    if exp_int < int(time.time()):
        return False
    expected = _storage_signature(rel, exp_int)
    return hmac.compare_digest(expected, str(sig))


def sign_media_url(
    url: str | None,
    ttl_seconds: int | None = None,
) -> str | None:
    """Sign a local ``/storage/...`` URL if needed; return others unchanged.

    * ``yadisk://`` references and ``/api/...`` URLs (including the already
      signed YD proxy) are returned as-is.
    * Absolute URLs keep their origin (scheme + host); only the path/query is
      rewritten with a fresh signature.
    * Signing is idempotent and deterministic within the expiry bucket.
    """
    if not url:
        return url
    raw = str(url)
    if raw.startswith("yadisk://") or raw.startswith("/api/"):
        return raw
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw
    path = parts.path
    if not path.startswith(MEDIA_PATH_PREFIX):
        return raw
    rel = unquote(path[len(MEDIA_PATH_PREFIX):])
    try:
        signed = build_signed_storage_url(rel, ttl_seconds)
    except ValueError:
        return raw
    signed_parts = urlsplit(signed)
    if parts.scheme or parts.netloc:
        return urlunsplit(
            (parts.scheme, parts.netloc, signed_parts.path, signed_parts.query, "")
        )
    return signed


def sign_media_fields(data: dict, fields: tuple[str, ...] = MEDIA_URL_FIELDS) -> dict:
    """Sign known media URL fields of a response dict in place and return it."""
    for field in fields:
        value = data.get(field)
        if value:
            data[field] = sign_media_url(value)
    return data
