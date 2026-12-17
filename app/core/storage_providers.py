"""
Storage provider abstraction for V-Portal platform.

This module provides a clean abstraction layer for storage operations,
currently supporting local file system storage with the ability to
extend to other providers in the future.
"""

import shutil
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional, Dict, Any
import structlog

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.storage import StorageConnection
from sqlalchemy import select

logger = structlog.get_logger()


class StorageProvider(ABC):
    """Abstract base class for storage providers."""
    
    @abstractmethod
    async def save_file(self, source_path: str, destination_path: str) -> str:
        """
        Save a file to storage.
        
        Args:
            source_path: Local path to the source file
            destination_path: Destination path in storage (relative)
            
        Returns:
            Public URL for accessing the file
        """
        pass
    
    @abstractmethod
    async def get_file(self, storage_path: str, local_path: str) -> bool:
        """
        Retrieve a file from storage.
        
        Args:
            storage_path: Path in storage (relative)
            local_path: Local path to save the file
            
        Returns:
            True if successful, False otherwise
        """
        pass
    
    @abstractmethod
    async def delete_file(self, storage_path: str) -> bool:
        """
        Delete a file from storage.
        
        Args:
            storage_path: Path in storage (relative)
            
        Returns:
            True if successful, False otherwise
        """
        pass
    
    @abstractmethod
    async def file_exists(self, storage_path: str) -> bool:
        """
        Check if a file exists in storage.
        
        Args:
            storage_path: Path in storage (relative)
            
        Returns:
            True if file exists, False otherwise
        """
        pass
    
    @abstractmethod
    def get_public_url(self, storage_path: str) -> str:
        """
        Get public URL for a file in storage.
        
        Args:
            storage_path: Path in storage (relative)
            
        Returns:
            Public URL for the file
        """
        pass
    
    @abstractmethod
    async def get_usage_stats(self, path: str = "") -> dict[str, Any]:
        """
        Get storage usage statistics.
        
        Args:
            path: Path to analyze (relative, empty for root)
            
        Returns:
            Dictionary with usage statistics
        """
        pass


class LocalStorageProvider(StorageProvider):
    """Local file system storage provider."""
    
    def __init__(self, base_path: str | None = None, public_url_base: str | None = None):
        """
        Initialize local storage provider.
        
        Args:
            base_path: Base path for storage files
            public_url_base: Base URL for public access
        """
        self.base_path = Path(base_path or settings.LOCAL_STORAGE_PATH)
        self.public_url_base = public_url_base or settings.LOCAL_STORAGE_PUBLIC_URL
        
        # Ensure base directory exists
        self.base_path.mkdir(parents=True, exist_ok=True)
        
        logger.info("local_storage_provider_initialized", 
                   base_path=str(self.base_path),
                   public_url_base=self.public_url_base)
    
    def _get_full_path(self, storage_path: str) -> Path:
        """Get a full path, rejecting ``..`` traversal outside the storage root."""
        storage_path = str(storage_path).lstrip('/\\')
        base = self.base_path.resolve()
        candidate = (base / storage_path).resolve()
        if candidate != base and base not in candidate.parents:
            raise ValueError("storage path escapes the configured root")
        return candidate
    
    async def save_file(self, source_path: str, destination_path: str) -> str:
        """Save a file to local storage."""
        source = Path(source_path)
        destination = self._get_full_path(destination_path)
        
        if not source.exists():
            raise FileNotFoundError(f"Source file not found: {source}")
        
        # Create destination directory if needed
        destination.parent.mkdir(parents=True, exist_ok=True)

        # Write to a temporary sibling and rename atomically, so an interrupted
        # upload can never leave a half-written file at the public path.
        import os
        import aiofiles
        temp = destination.with_name(destination.name + ".part")
        try:
            written = 0
            async with aiofiles.open(source, 'rb') as src, aiofiles.open(temp, 'wb') as dst:
                chunk_size = 1024 * 1024  # 1MB chunks
                while True:
                    chunk = await src.read(chunk_size)
                    if not chunk:
                        break
                    await dst.write(chunk)
                    written += len(chunk)
            if written != source.stat().st_size:
                raise IOError(f"Incomplete copy: {written} of {source.stat().st_size} bytes")
            os.replace(temp, destination)
        except Exception as exc:
            logger.error("file_save_error",
                        source_path=str(source),
                        destination_path=str(destination),
                        error=str(exc))
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
            raise

        logger.info("file_saved_to_local_storage",
                   source_path=str(source),
                   destination_path=str(destination))

        return self.get_public_url(destination_path)
    
    async def get_file(self, storage_path: str, local_path: str) -> bool:
        """Retrieve a file from local storage."""
        source = self._get_full_path(storage_path)
        destination = Path(local_path)
        
        if not source.exists():
            return False
        
        # Create destination directory if needed
        destination.parent.mkdir(parents=True, exist_ok=True)
        
        # Copy file using asyncio to avoid blocking the event loop
        import aiofiles
        try:
            async with aiofiles.open(source, 'rb') as src, aiofiles.open(destination, 'wb') as dst:
                chunk_size = 1024 * 1024  # 1MB chunks
                while True:
                    chunk = await src.read(chunk_size)
                    if not chunk:
                        break
                    await dst.write(chunk)
        except Exception as exc:
            logger.error("file_retrieve_error",
                        storage_path=storage_path,
                        local_path=str(destination),
                        error=str(exc))
            return False
        
        logger.info("file_retrieved_from_local_storage",
                   storage_path=storage_path,
                   local_path=str(destination))
        
        return True
    
    async def delete_file(self, storage_path: str) -> bool:
        """Delete a file from local storage."""
        file_path = self._get_full_path(storage_path)
        
        if not file_path.exists():
            return False
        
        try:
            if file_path.is_file():
                file_path.unlink()
            elif file_path.is_dir():
                # Use asyncio.to_thread for blocking rmtree operation
                import asyncio
                await asyncio.to_thread(shutil.rmtree, file_path)
            
            logger.info("file_deleted_from_local_storage", storage_path=storage_path)
            return True
        except Exception as e:
            logger.error("failed_to_delete_file_from_local_storage", 
                        storage_path=storage_path, error=str(e))
            return False
    
    async def file_exists(self, storage_path: str) -> bool:
        """Check if a file exists in local storage."""
        file_path = self._get_full_path(storage_path)
        return file_path.exists()
    
    def get_public_url(self, storage_path: str) -> str:
        """Get public URL for a file in local storage."""
        # Normalize path: replace backslashes with forward slashes (Windows compatibility)
        # and remove leading slash
        storage_path = str(storage_path).replace('\\', '/').lstrip('/')
        # Не дублировать префикс: если путь уже начинается с storage/, убрать его
        if storage_path.lower().startswith("storage/"):
            storage_path = storage_path[8:].lstrip("/")
        # Canonical (unsigned) path stored in the DB. Responses sign it with
        # ``app.utils.signed_urls.sign_media_url`` before handing it to clients;
        # unsigned requests to /storage are rejected.
        return f"/storage/{storage_path}"
    
    async def get_usage_stats(self, path: str = "") -> dict[str, Any]:
        """Get storage usage statistics for local storage."""
        target_path = self._get_full_path(path)
        
        if not target_path.exists():
            return {
                "total_files": 0,
                "total_size_bytes": 0,
                "total_size_mb": 0,
                "path": str(target_path),
                "exists": False
            }
        
        total_size = 0
        file_count = 0
        
        if target_path.is_file():
            total_size = target_path.stat().st_size
            file_count = 1
        else:
            for item in target_path.rglob("*"):
                if item.is_file():
                    total_size += item.stat().st_size
                    file_count += 1
        
        return {
            "total_files": file_count,
            "total_size_bytes": total_size,
            "total_size_mb": round(total_size / (1024 * 1024), 2),
            "path": str(target_path),
            "exists": True
        }


# Global storage provider instance
_storage_provider: StorageProvider | None = None


def get_storage_provider() -> StorageProvider:
    """
    Get the configured storage provider instance.
    
    Returns:
        StorageProvider: The configured storage provider
    """
    global _storage_provider
    
    if _storage_provider is None:
        _storage_provider = LocalStorageProvider()
        logger.info("storage_provider_created", provider="LocalStorageProvider")
    
    return _storage_provider


def reset_storage_provider() -> None:
    """Reset the global storage provider instance (for testing)."""
    global _storage_provider
    _storage_provider = None


async def get_provider_for_company(company) -> StorageProvider:
    """
    Resolve the correct storage provider for a given company.

    For companies with ``storage_provider == 'yandex_disk'`` and a valid token,
    returns a :class:`YandexDiskStorageProvider`.  Falls back to the default
    local provider, or to an active Yandex Disk storage connection when the
    company token is missing.

    Args:
        company: A :class:`Company` SQLAlchemy model instance.

    Returns:
        An appropriate ``StorageProvider`` implementation.
    """
    if (
        getattr(company, "storage_provider", "local") == "yandex_disk"
        and getattr(company, "yandex_disk_token", None)
    ):
        from app.utils.token_encryption import token_encryption
        from app.core.yandex_disk_provider import YandexDiskStorageProvider

        creds = token_encryption.decrypt_credentials(company.yandex_disk_token)
        oauth_token = creds.get("access_token", "")
        if oauth_token:
            folder_name = getattr(company, "slug", None) or getattr(company, "name", "VertexAR")
            return YandexDiskStorageProvider(oauth_token=oauth_token, base_prefix=folder_name)
        logger.warning(
            "yd_token_missing_after_decrypt",
            company_id=company.id,
        )

    if getattr(company, "storage_provider", "local") == "yandex_disk":
        from app.utils.token_encryption import token_encryption
        from app.core.yandex_disk_provider import YandexDiskStorageProvider

        async with AsyncSessionLocal() as session:
            stmt = (
                select(StorageConnection)
                .where(StorageConnection.provider == "yandex_disk")
                .where(StorageConnection.is_active == True)
                .limit(1)
            )
            result = await session.execute(stmt)
            conn = result.scalar_one_or_none()
            if conn:
                storage_metadata = getattr(conn, "storage_metadata", None) or {}
                raw_credentials = storage_metadata.get("credentials")
                if isinstance(raw_credentials, str):
                    try:
                        creds = token_encryption.decrypt_credentials(raw_credentials)
                        oauth_token = creds.get("access_token", "")
                        if oauth_token:
                            folder_name = getattr(company, "slug", None) or getattr(company, "name", "VertexAR")
                            return YandexDiskStorageProvider(oauth_token=oauth_token, base_prefix=folder_name)
                    except Exception as exc:
                        logger.warning(
                            "yd_storage_connection_decrypt_failed",
                            connection_id=conn.id,
                            error=str(exc),
                        )

    return get_storage_provider()