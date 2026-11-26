import pytest

from app.core.config import Settings


def _settings(**overrides) -> Settings:
    values = {
        "DATABASE_URL": "sqlite+aiosqlite:///./disposable.db",
        "SECRET_KEY": "test-secret-key-for-development-min-32-chars",
        "ADMIN_DEFAULT_PASSWORD": "not-a-production-password",
        "ENVIRONMENT": "testing",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_sqlite_is_allowed_only_for_explicit_test_environment():
    test_settings = _settings()
    test_settings.validate_sensitive_defaults()

    development = _settings(ENVIRONMENT="development")
    with pytest.raises(ValueError, match="SQLite is allowed only"):
        development.validate_sensitive_defaults()


def test_admin_v2_company_allow_list_is_parsed():
    value = _settings(ADMIN_V2_COMPANY_IDS=" 7,12, 42 ")
    assert value.admin_v2_company_ids == {7, 12, 42}


def test_admin_v2_company_allow_list_rejects_invalid_ids():
    with pytest.raises(ValueError, match="positive integer IDs"):
        _settings(ADMIN_V2_COMPANY_IDS="7,wrong")
