from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Optional, List
from datetime import datetime
from enum import Enum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

class SettingCategory(str, Enum):
    GENERAL = "general"
    SECURITY = "security"
    STORAGE = "storage"
    NOTIFICATIONS = "notifications"
    API = "api"
    INTEGRATIONS = "integrations"
    AR = "ar"
    BACKUP = "backup"

class SettingDataType(str, Enum):
    STRING = "string"
    INTEGER = "integer"
    BOOLEAN = "boolean"
    JSON = "json"

class SystemSettingsBase(BaseModel):
    key: str = Field(..., min_length=1, max_length=100)
    value: str | None = None
    data_type: SettingDataType = SettingDataType.STRING
    category: SettingCategory = SettingCategory.GENERAL
    description: str | None = None
    is_public: bool = False

class SystemSettingsCreate(SystemSettingsBase):
    pass

class SystemSettingsUpdate(BaseModel):
    value: str | None = None
    data_type: SettingDataType | None = None
    description: str | None = None
    is_public: bool | None = None

class SystemSettingsResponse(SystemSettingsBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    updated_at: datetime

# Settings group schemas for frontend
class GeneralSettings(BaseModel):
    site_title: str = "V-Portal B2B Platform"
    admin_email: str = "admin@vertexar.com"
    site_description: str = "B2B SaaS platform for creating AR content based on image recognition (NFT markers)"
    maintenance_mode: bool = False
    timezone: str = "UTC"
    language: str = "en"
    default_subscription_years: int = 1

    @field_validator("timezone")
    @classmethod
    def validate_iana_timezone(cls, value: str) -> str:
        """Playback, calendar and simulator must share a valid IANA zone."""
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, TypeError):
            raise ValueError("timezone must be a valid IANA timezone name")
        return value


class SecuritySettings(BaseModel):
    password_min_length: int = 8
    session_timeout: int = 60
    require_2fa: bool = False
    telegram_2fa_chat_id: str | None = None
    max_login_attempts: int = 5
    lockout_duration: int = 300
    api_rate_limit: int = 100
    
class StorageSettings(BaseModel):
    default_storage: str = "local"
    max_file_size: int = 100
    cdn_enabled: bool = False
    cdn_url: str | None = None
    backup_enabled: bool = True
    backup_retention_days: int = 30
    
class NotificationSettings(BaseModel):
    email_enabled: bool = True
    notification_recipient_email: str = "admin@vertexar.com"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str = "noreply@vertexar.com"
    telegram_enabled: bool = False
    telegram_bot_token: str | None = None
    telegram_admin_chat_id: str | None = None
    telegram_alerts_enabled: bool = False
    alert_on_critical: bool = True
    alert_on_warning: bool = False
    alert_on_backup_failed: bool = True
    alert_on_storage_failed: bool = True
    alert_on_health_degraded: bool = True
    
class APISettings(BaseModel):
    api_keys_enabled: bool = True
    webhook_enabled: bool = False
    webhook_url: str | None = None
    documentation_public: bool = True
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:8000"]
    
class IntegrationSettings(BaseModel):
    google_oauth_enabled: bool = False
    google_client_id: str | None = None
    payment_provider: str = "stripe"
    stripe_public_key: str | None = None
    analytics_enabled: bool = False
    analytics_provider: str = "google"
    
class ARSettings(BaseModel):
    mindar_max_features: int = 1000
    marker_generation_enabled: bool = True
    thumbnail_quality: int = 80
    video_processing_enabled: bool = True
    default_ar_viewer_theme: str = "default"
    default_content_lifetime_years: int = 30
    
class BackupSettings(BaseModel):
    """Database backup configuration."""

    backup_enabled: bool = False
    backup_company_id: int | None = None
    backup_yd_folder: str = "backups"
    backup_schedule: str = "daily"
    backup_cron: str = "0 3 * * *"

    # Legacy retention knobs. These are *not* applied: the GFS ladder below
    # always governs, because these fields carry non-None defaults and so the
    # ladder can never be "absent". They are kept only so existing
    # ``system_settings`` rows and API payloads keep loading, and they are no
    # longer exposed in the admin UI.
    backup_retention_days: int = 30
    backup_max_copies: int = 30

    # GFS retention ladder (docs/BACKUP_AND_RECOVERY.md §8). Rotation keeps the
    # newest artifact of each of the N newest days / ISO weeks / months / years
    # instead of "the N newest copies", which is the only way to still have a
    # restore point from a month ago. Zero is a valid value and means "keep
    # nothing at this resolution"; all four at zero is rejected by the settings
    # route because it would delete every backup.
    backup_keep_daily: int = 7
    backup_keep_weekly: int = 4
    backup_keep_monthly: int = 12
    backup_keep_yearly: int = 3


class AllSettings(BaseModel):
    general: GeneralSettings
    security: SecuritySettings
    storage: StorageSettings
    notifications: NotificationSettings
    api: APISettings
    integrations: IntegrationSettings
    ar: ARSettings
    backup: BackupSettings
