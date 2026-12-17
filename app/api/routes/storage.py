import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import Optional
from datetime import datetime, UTC
from urllib.parse import parse_qs, unquote, urlsplit

import httpx

from app.core.database import get_db
from app.core.storage_providers import get_storage_provider
from app.core.storage_providers import get_provider_for_company
from app.models.storage import StorageConnection
from app.models.company import Company
from app.models.user import User
from app.api.deps_authz import require_company_access, require_permission
from app.api.routes.auth import get_current_active_user
from app.schemas.storage import StorageConnectionCreate, StorageUsageStats

logger = structlog.get_logger()
router = APIRouter()


def _utcnow_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


@router.post("/connections")
async def create_connection(
    connection_data: StorageConnectionCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Create a new local storage connection."""
    if not getattr(current_user, 'is_super_admin', False):
        raise HTTPException(status_code=403, detail="Only super admins can create storage connections")
    conn = StorageConnection(
        name=connection_data.name,
        provider="local_disk",  # Always local_disk now
        base_path=connection_data.base_path,
        is_active=True,
        is_default=connection_data.is_default,
        storage_metadata={},
        created_by=current_user.id,
    )
    db.add(conn)
    await db.flush()
    await db.commit()
    await db.refresh(conn)
    return conn


@router.post("/connections/{connection_id}/test")
async def test_connection(
    connection_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Test a storage connection."""
    conn = await db.get(StorageConnection, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found")

    if not getattr(current_user, 'is_super_admin', False):
        if not ((conn.created_by == current_user.id) or conn.is_default):
            raise HTTPException(status_code=403, detail="Access denied to this connection")

    try:
        # Test local storage by checking if base path exists and is accessible
        from pathlib import Path
        base_path = Path(conn.base_path)
        
        if not base_path.exists():
            result = {
                "status": "error",
                "message": f"Base path does not exist: {conn.base_path}",
                "tested_at": _utcnow_naive().isoformat()
            }
        elif not base_path.is_dir():
            result = {
                "status": "error", 
                "message": f"Base path is not a directory: {conn.base_path}",
                "tested_at": _utcnow_naive().isoformat()
            }
        else:
            # Try to create a test file
            try:
                test_file = base_path / ".storage_test"
                test_file.write_text("test")
                test_file.unlink()
                
                result = {
                    "status": "success",
                    "message": "Local storage connection test successful",
                    "tested_at": _utcnow_naive().isoformat(),
                    "base_path": str(base_path),
                    "writable": True
                }
            except Exception as e:
                result = {
                    "status": "error",
                    "message": f"Base path is not writable: {str(e)}",
                    "tested_at": _utcnow_naive().isoformat()
                }
    except Exception as e:
        result = {
            "status": "error",
            "message": f"Connection test failed: {str(e)}",
            "tested_at": _utcnow_naive().isoformat()
        }

    conn.last_tested_at = _utcnow_naive()
    conn.test_status = result.get("status")
    conn.test_error = result.get("message") if result.get("status") == "error" else None
    await db.commit()

    return result


@router.get("/connections/{connection_id}/stats")
async def get_storage_stats(
    connection_id: int,
    request: Request,
    path: str = "",
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Get storage usage statistics for a connection."""
    conn = await db.get(StorageConnection, connection_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connection not found")

    if not getattr(current_user, 'is_super_admin', False):
        if not ((conn.created_by == current_user.id) or conn.is_default):
            raise HTTPException(status_code=403, detail="Access denied to this connection")
    
    # Use the storage provider to get stats
    storage_provider = get_storage_provider()
    stats = await storage_provider.get_usage_stats(path)
    
    return StorageUsageStats(**stats)


@router.put("/companies/{company_id}/storage")
async def set_company_storage(
    company_id: int,
    request: Request,
    storage_connection_id: int = None,
    storage_path: str = None,
    company: Company = Depends(require_company_access),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("organization.manage")),
):
    """Set storage configuration for a company."""
    company = company

    if storage_connection_id is not None:
        company.storage_connection_id = storage_connection_id
    if storage_path is not None:
        company.storage_path = storage_path
    await db.commit()

    return {"status": "updated"}


@router.get("/connections")
async def list_storage_connections(
    request: Request,
    is_active: bool | None = Query(None, description="Filter by active status"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    List local storage connections with optional filtering.
    Returns safe metadata without exposing sensitive information.
    """
    query = select(StorageConnection).where(StorageConnection.provider == "local_disk")

    if not getattr(current_user, 'is_super_admin', False):
        query = query.where(
            (StorageConnection.created_by == current_user.id) | (StorageConnection.is_default)
        )

    if is_active is not None:
        query = query.where(StorageConnection.is_active == is_active)

    query = query.order_by(StorageConnection.created_at.desc())

    result = await db.execute(query)
    connections = result.scalars().all()

    safe_connections = []
    for conn in connections:
        safe_conn = {
            "id": conn.id,
            "name": conn.name,
            "provider": conn.provider,
            "is_active": conn.is_active,
            "is_default": conn.is_default,
            "base_path": conn.base_path,
            "test_status": conn.test_status,
            "last_tested_at": conn.last_tested_at.isoformat() if conn.last_tested_at else None,
            "created_at": conn.created_at.isoformat() if conn.created_at else None,
            "updated_at": conn.updated_at.isoformat() if conn.updated_at else None,
            "metadata": conn.storage_metadata or {},
        }
        safe_connections.append(safe_conn)

    return safe_connections


# ------------------------------------------------------------------
# Yandex Disk proxy — stream files for admin panel preview
# ------------------------------------------------------------------

_YD_MIME_MAP = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
    "mp4": "video/mp4",
    "webm": "video/webm",
    "mov": "video/quicktime",
}


@router.api_route("/authorize-media", methods=["GET", "HEAD"], include_in_schema=False)
async def authorize_media_request(request: Request):
    """Validate a signed ``/storage/...`` request for Nginx ``auth_request``.

    Nginx cannot evaluate our HMAC-SHA256 scheme natively (``secure_link`` is
    MD5-only), so the ``/storage/`` location asks the backend before serving
    the file itself.  The backend never sees the file bytes; it only confirms
    that the ``exp``/``sig`` query pair matches the requested path.  Unsigned
    legacy links receive 403 and never reach the filesystem.
    """
    from app.utils.signed_urls import MEDIA_PATH_PREFIX, verify_storage_signature

    original_uri = request.headers.get("x-original-uri") or ""
    if not original_uri:
        raise HTTPException(status_code=403, detail="Missing original URI")
    parsed = urlsplit(original_uri)
    decoded_path = unquote(parsed.path or "")
    if not decoded_path.startswith(MEDIA_PATH_PREFIX):
        raise HTTPException(status_code=403, detail="Invalid media path")
    relative_path = decoded_path[len(MEDIA_PATH_PREFIX):]
    query = parse_qs(parsed.query, keep_blank_values=True)
    exp = query.get("exp", [None])[0]
    sig = query.get("sig", [None])[0]
    if not verify_storage_signature(relative_path, exp, sig):
        raise HTTPException(status_code=403, detail="Invalid or expired media signature")
    return {"ok": True}


@router.get("/yd-file")
async def proxy_yandex_disk_file(
    request: Request,
    path: str = Query(..., description="Relative file path on Yandex Disk"),
    company_id: int = Query(..., description="Company ID that owns the file"),
    exp: int | None = Query(None, description="Signature expiry (unix seconds)"),
    sig: str | None = Query(None, description="HMAC signature of (path, company_id, exp)"),
    db: AsyncSession = Depends(get_db),
):
    """Proxy-stream a file from Yandex Disk for viewer/manifest.

    Access requires a valid, unexpired HMAC signature (see
    ``app.utils.signed_urls``) so that the proxy cannot be used to read
    arbitrary files of other tenants. Supports HTTP Range requests so that
    ``<video>`` elements can seek.
    """
    from app.utils.signed_urls import verify_yd_file_signature

    if not verify_yd_file_signature(path, company_id, exp, sig):
        raise HTTPException(status_code=403, detail="Invalid or expired media signature")

    company = await db.get(Company, company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")

    if company.storage_provider != "yandex_disk" or not company.yandex_disk_token:
        raise HTTPException(
            status_code=400,
            detail="Company does not use Yandex Disk storage",
        )

    from app.core.yandex_disk_provider import YandexDiskStorageProvider

    provider = await get_provider_for_company(company)
    if not isinstance(provider, YandexDiskStorageProvider):
        raise HTTPException(status_code=400, detail="Provider mismatch")

    download_url = await provider.get_download_url(path)
    if not download_url:
        raise HTTPException(status_code=404, detail="File not found on Yandex Disk")

    # Determine MIME type from extension
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    content_type = _YD_MIME_MAP.get(ext, "application/octet-stream")

    range_header = request.headers.get("range")

    # Build upstream request headers — pass Range through to YD
    upstream_headers: dict = {}
    if range_header:
        upstream_headers["Range"] = range_header

    # Open a persistent client that stays alive while the response streams.
    # The generator's ``finally`` block ensures proper cleanup.
    client = httpx.AsyncClient(timeout=120.0)

    try:
        upstream = await client.send(
            client.build_request(
                "GET", download_url, headers=upstream_headers,
            ),
            stream=True,
            follow_redirects=True,
        )
        upstream.raise_for_status()
    except httpx.HTTPStatusError:
        await client.aclose()
        raise HTTPException(status_code=502, detail="Yandex Disk download failed")
    except Exception:
        await client.aclose()
        raise HTTPException(status_code=502, detail="Yandex Disk connection error")

    response_headers: dict = {
        "Cache-Control": "private, max-age=1800",
        "Accept-Ranges": "bytes",
    }

    # Pass through Content-Length / Content-Range from upstream
    for key in ("content-length", "content-range"):
        value = upstream.headers.get(key)
        if value:
            # Use canonical header casing
            response_headers[key.title()] = value

    status_code = upstream.status_code  # 200 or 206

    async def _body():
        """Stream chunks from the Yandex Disk download URL."""
        try:
            async for chunk in upstream.aiter_bytes(chunk_size=65_536):
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    logger.info("yd_proxy_stream", company_id=company_id, path=path)
    return StreamingResponse(
        _body(),
        status_code=status_code,
        media_type=content_type,
        headers=response_headers,
    )
