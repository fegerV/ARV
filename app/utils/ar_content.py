"""
AR Content utilities for storage paths and QR code generation.

Supports both local and Yandex Disk storage providers via the
``StorageProvider`` abstraction.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional, TYPE_CHECKING
import qrcode
from PIL import Image, ImageDraw, ImageFont
import io
import aiofiles
import re

from app.core.config import settings
from app.core.storage_providers import get_storage_provider
from app.utils.slug_utils import generate_slug

if TYPE_CHECKING:
    from app.core.storage_providers import StorageProvider


def sanitize_filename(name: str, max_length: int = 100) -> str:
    """Convert name to filesystem-safe slug.
    
    Args:
        name: Original name to sanitize
        max_length: Maximum length of the resulting slug
        
    Returns:
        Sanitized filename-safe string
    """
    if not name:
        return "unnamed"
    
    # Replace spaces with underscores
    name = name.replace(' ', '_')
    
    # Remove or replace problematic characters for Windows/Linux filesystems
    # Windows: < > : " / \ | ? *
    # Linux: / (and null byte, but we handle that separately)
    name = re.sub(r'[<>:"/\\|?*\x00]', '', name)
    
    # Remove multiple underscores and dots
    name = re.sub(r'[_.]+', '_', name)
    
    # Remove leading/trailing dots and underscores
    name = name.strip('._')
    
    # Limit length
    if len(name) > max_length:
        name = name[:max_length]
    
    # If empty after sanitization, use default
    if not name:
        return "unnamed"
    
    return name


def build_ar_content_storage_path(
    company_id: int, 
    project_id: int, 
    order_number: str,
    company_name: str | None = None,
    project_name: str | None = None
) -> Path:
    """Build the storage path for AR content.
    
    Structure: {STORAGE_BASE_PATH}/VertexAR/{project_slug}/{order_number}
    
    Uses transliterated slug for project name to avoid Cyrillic issues in file paths.
    
    Args:
        company_id: The company ID (not used in path)
        project_id: The project ID
        order_number: The order number for the AR content
        company_name: Optional company name (not used in path)
        project_name: Optional project name (will be transliterated and sanitized)
        
    Returns:
        Path object for the AR content storage directory
    """
    # Base path
    base_path = Path(settings.STORAGE_BASE_PATH) / "VertexAR"
    
    # Build project folder: use transliterated slug instead of raw name
    if project_name:
        # Use generate_slug which includes transliteration for Cyrillic
        project_folder = generate_slug(project_name)
        # Fallback to sanitize_filename if slug is empty
        if not project_folder:
            project_folder = sanitize_filename(project_name)
    else:
        project_folder = f"Project_{project_id}"
    
    # Build order folder: {order_number}
    order_folder = sanitize_filename(order_number, max_length=50)
    
    return base_path / project_folder / order_folder


async def get_ar_content_storage_path(ar_content, db = None) -> Path:
    """Get storage path for AR content.
    
    Builds path using company and project names.
    
    Args:
        ar_content: ARContent model instance
        db: Optional database session to load relations if needed
        
    Returns:
        Path object for the AR content storage directory
    """
    # Build new path using company and project names
    company_name = None
    project_name = None
    
    # Try to get names from loaded relations
    if hasattr(ar_content, 'company') and ar_content.company:
        company_name = ar_content.company.name
    if hasattr(ar_content, 'project') and ar_content.project:
        project_name = ar_content.project.name
    
    # If relations not loaded and db provided, load them
    if db and (not company_name or not project_name):
        from sqlalchemy.orm import selectinload
        from sqlalchemy import select
        from app.models.ar_content import ARContent
        stmt = select(ARContent).options(
            selectinload(ARContent.company),
            selectinload(ARContent.project)
        ).where(ARContent.id == ar_content.id)
        result = await db.execute(stmt)
        ar_content_loaded = result.scalar_one()
        if not company_name and ar_content_loaded.company:
            company_name = ar_content_loaded.company.name
        if not project_name and ar_content_loaded.project:
            project_name = ar_content_loaded.project.name
    
    # Build new path
    return build_ar_content_storage_path(
        company_id=ar_content.company_id,
        project_id=ar_content.project_id,
        order_number=ar_content.order_number,
        company_name=company_name,
        project_name=project_name
    )


def build_public_url(
    storage_path: Path,
    provider: "StorageProvider" | None = None,
) -> str:
    """Convert a storage path to a public URL using the storage provider.

    Args:
        storage_path: The absolute storage path (or relative for YD).
        provider: Explicit provider.  Falls back to the default local one.

    Returns:
        Public URL for accessing the file.
    """
    storage_provider = provider or get_storage_provider()

    # Convert absolute path to relative path
    base_path = Path(settings.STORAGE_BASE_PATH)

    try:
        relative_path = storage_path.relative_to(base_path)
        relative_path_str = str(relative_path).replace('\\', '/')
        return storage_provider.get_public_url(relative_path_str)
    except ValueError:
        # If path is not under base_path, extract relative path from VertexAR
        path_str = str(storage_path).replace('\\', '/')
        if 'VertexAR' in path_str:
            vertexar_index = path_str.find('VertexAR')
            relative_path_str = path_str[vertexar_index:]
            relative_path_str = relative_path_str.replace('\\', '/')
            return storage_provider.get_public_url(relative_path_str)

        # Fallback: use just the filename
        return f"/storage/{storage_path.name}"


def build_unique_link(unique_id: str) -> str:
    """Build the unique public link for AR content.
    
    Args:
        unique_id: The unique UUID for the AR content
        
    Returns:
        Public link URL
    """
    return f"/view/{unique_id}"


async def generate_qr_code(
    unique_id: str,
    storage_path: Path,
    provider: "StorageProvider" | None = None,
    order_number: str | None = None,
) -> str:
    """Generate QR code for AR content and save it to storage.

    Args:
        unique_id: The unique UUID for the AR content.
        storage_path: The storage directory path for the AR content.
        provider: Explicit storage provider (uses local if ``None``).
        order_number: Optional order number to print above the QR code.

    Returns:
        Public URL of the generated QR code.
    """
    unique_link = build_unique_link(unique_id)
    unique_url = f"{settings.PUBLIC_URL.rstrip('/')}{unique_link}"
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(unique_url)
    qr.make(fit=True)

    qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    qr_img = compose_printable_qr(qr_img, order_number=order_number)

    # Render to bytes
    img_byte_arr = io.BytesIO()
    qr_img.save(img_byte_arr, format='PNG')
    qr_bytes = img_byte_arr.getvalue()

    # Check if provider is Yandex Disk
    from app.core.yandex_disk_provider import YandexDiskStorageProvider
    if isinstance(provider, YandexDiskStorageProvider):
        relative = str(storage_path).replace("\\", "/").lstrip("/")
        dest = f"{relative}/qr_code.png"
        return await provider.save_file_bytes(qr_bytes, dest)

    # Local: write to disk directly
    qr_code_path = storage_path / "qr_code.png"
    qr_code_path.parent.mkdir(parents=True, exist_ok=True)
    async with aiofiles.open(qr_code_path, "wb") as f:
        await f.write(qr_bytes)

    return build_public_url(qr_code_path, provider=provider)


def _load_qr_font(size: int) -> ImageFont.ImageFont:
    """Load a bold system font for printable QR labels."""
    font_candidates = [
        "DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/local/share/fonts/dejavu/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/Arialbd.ttf",
    ]
    for font_path in font_candidates:
        try:
            return ImageFont.truetype(font_path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _draw_centered_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    y: int,
    font: ImageFont.ImageFont,
    canvas_width: int,
) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    text_width = bbox[2] - bbox[0]
    draw.text(((canvas_width - text_width) / 2, y), text, fill="black", font=font)


def compose_printable_qr(
    qr_img: Image.Image,
    order_number: str | None = None,
    site_label: str = "VERTEX-ART.RU",
) -> Image.Image:
    """Compose a print-ready QR label with order number and site text."""
    canvas_size = 600
    qr_size = 390
    frame_left = 54
    frame_top = 52
    frame_size = 492

    canvas = Image.new("RGB", (canvas_size, canvas_size), "white")
    draw = ImageDraw.Draw(canvas)

    top_label = (order_number or "").strip()
    if top_label:
        _draw_centered_text(draw, top_label, 7, _load_qr_font(40), canvas_size)

    draw.rectangle(
        [
            (frame_left, frame_top),
            (frame_left + frame_size, frame_top + frame_size),
        ],
        outline="black",
        width=1,
    )

    qr_resized = qr_img.convert("RGB").resize((qr_size, qr_size), Image.Resampling.NEAREST)
    canvas.paste(qr_resized, ((canvas_size - qr_size) // 2, 101))

    _draw_centered_text(draw, site_label.upper(), 551, _load_qr_font(36), canvas_size)
    return canvas


async def save_uploaded_file(
    upload_file,
    destination_path: Path,
    provider: "StorageProvider" | None = None,
    relative_storage_path: str | None = None,
) -> str | None:
    """Save an uploaded file to the destination path asynchronously.

    For local storage the file is written to *destination_path* directly.
    For Yandex Disk the file is first read into memory and then uploaded
    via ``provider.save_file_bytes``.

    Args:
        upload_file: The uploaded file object (FastAPI ``UploadFile``).
        destination_path: The local destination path (used for local storage).
        provider: Explicit storage provider.
        relative_storage_path: Relative path on the remote provider
            (e.g. ``company_slug/project_slug/001/marker.png``).

    Returns:
        ``yadisk://…`` reference for remote providers, ``None`` for local.
    """
    from app.core.yandex_disk_provider import YandexDiskStorageProvider

    if isinstance(provider, YandexDiskStorageProvider) and relative_storage_path:
        # Read full file into bytes and upload
        content = await upload_file.read()
        import hashlib
        upload_file.media_checksum = hashlib.sha256(content).hexdigest()
        upload_file.media_size_bytes = len(content)
        return await provider.save_file_bytes(content, relative_storage_path)

    # Local storage — write to a sibling temp file and atomically replace the
    # destination so a failed/partial upload never truncates working media.
    import hashlib
    import os
    from uuid import uuid4

    digest = hashlib.sha256()
    size = 0
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = destination_path.with_name(f".{destination_path.name}.{uuid4().hex}.part")
    try:
        async with aiofiles.open(temp_path, "wb") as f:
            while chunk := await upload_file.read(1024 * 1024):
                await f.write(chunk)
                digest.update(chunk)
                size += len(chunk)
        os.replace(temp_path, destination_path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    upload_file.media_checksum = digest.hexdigest()
    upload_file.media_size_bytes = size
    return None


def validate_email_format(email: str) -> bool:
    """Validate email format using regex.
    
    Args:
        email: Email address to validate
        
    Returns:
        True if email is valid, False otherwise
    """
    email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(email_pattern, email) is not None


def validate_photo_file(upload_file, max_size: int = 10 * 1024 * 1024) -> None:
    """Validate uploaded photo: size, MIME type, and magic bytes.

    Raises HTTPException on invalid input.
    """
    from fastapi import HTTPException

    filename = (upload_file.filename or "").lower()
    allowed_extensions = {".jpeg", ".jpg", ".png"}
    if not any(filename.endswith(ext) for ext in allowed_extensions):
        raise HTTPException(status_code=400, detail="Photo must be JPEG or PNG")

    if upload_file.content_type not in {"image/jpeg", "image/png"}:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported photo MIME type: {upload_file.content_type}. Allowed: image/jpeg, image/png",
        )

    if upload_file.size is not None and upload_file.size > max_size:
        raise HTTPException(
            status_code=413,
            detail=f"Photo file too large. Maximum size: {max_size // (1024 * 1024)}MB",
        )

    try:
        upload_file.file.seek(0)
        with Image.open(upload_file.file) as img:
            if img.format not in {"JPEG", "PNG"}:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid image format: {img.format}. Allowed: JPEG, PNG",
                )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid image file: {exc}")
    finally:
        upload_file.file.seek(0)


def validate_file_extension(filename: str, allowed_extensions: list) -> bool:
    """Validate file extension against allowed extensions.
    
    Args:
        filename: Name of the file to validate
        allowed_extensions: List of allowed extensions (without dots)
        
    Returns:
        True if extension is allowed, False otherwise
    """
    ext = Path(filename).suffix.lower()[1:]  # Remove the dot
    return ext in allowed_extensions


def validate_file_size(file_size: int, max_size: int) -> bool:
    """Validate file size against maximum allowed size.
    
    Args:
        file_size: Size of the file in bytes
        max_size: Maximum allowed size in bytes
        
    Returns:
        True if file size is within limits, False otherwise
    """
    return file_size <= max_size


async def generate_thumbnail(
    image_path: Path,
    thumbnail_path: Path,
    size: tuple = (200, 200),
    provider: "StorageProvider" | None = None,
    relative_storage_path: str | None = None,
) -> str | None:
    """Generate a thumbnail for an image.

    Args:
        image_path: Path to the original image (local temp file).
        thumbnail_path: Path where the thumbnail will be saved (local).
        size: Tuple of (width, height) for the thumbnail.
        provider: Explicit storage provider.
        relative_storage_path: Remote path for Yandex Disk, e.g.
            ``slug/project/001/thumbnail.png``.

    Returns:
        ``yadisk://…`` reference for remote, ``None`` for local.
    """
    from app.core.yandex_disk_provider import YandexDiskStorageProvider

    with Image.open(image_path) as img:
        img.thumbnail(size, Image.Resampling.LANCZOS)
        thumb = Image.new('RGB', size, (255, 255, 255))
        offset = ((size[0] - img.size[0]) // 2, (size[1] - img.size[1]) // 2)
        thumb.paste(img, offset)

        if isinstance(provider, YandexDiskStorageProvider) and relative_storage_path:
            buf = io.BytesIO()
            thumb.save(buf, format="PNG", optimize=True, quality=85)
            return await provider.save_file_bytes(buf.getvalue(), relative_storage_path)

        # Local: save directly
        thumbnail_path.parent.mkdir(parents=True, exist_ok=True)
        thumb.save(thumbnail_path, optimize=True, quality=85)
        return None
