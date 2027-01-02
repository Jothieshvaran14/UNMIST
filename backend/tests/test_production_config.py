"""Production configuration validation.

These tests prove the deployment cannot start with a development default or an
unsafe value: missing database, SQLite in production, wildcard CORS, missing
trusted hosts, weak secrets, and incomplete S3 configuration all fail loudly.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.config import ConfigurationError, load_settings

REPO = Path(__file__).resolve().parents[2]

PRODUCTION_ENV = {
    "ENVIRONMENT": "production",
    "SECRET_KEY": "a-real-production-secret-key-that-is-at-least-32-chars",
    "DATABASE_URL": "postgresql+psycopg2://unmist:secret@db:5432/unmist",
    "CORS_ALLOWED_ORIGINS": "https://app.example.com",
    "TRUSTED_HOSTS": "api.example.com",
    "STORAGE_BACKEND": "s3",
    "STORAGE_S3_BUCKET": "unmist-private",
    "STORAGE_S3_REGION": "us-east-1",
    "STORAGE_S3_ACCESS_KEY_ID": "AKIAEXAMPLE",
    "STORAGE_S3_SECRET_ACCESS_KEY": "example-secret",
}


@pytest.fixture()
def production_env(monkeypatch):
    for key, value in PRODUCTION_ENV.items():
        monkeypatch.setenv(key, value)
    for key in (
        "DEBUG",
        "TEST_DATABASE_URL",
        "STORAGE_LOCAL_DIR",
        "STORAGE_S3_ENDPOINT_URL",
        "STORAGE_S3_USE_SSL",
        "STORAGE_S3_ADDRESSING_STYLE",
        "STORAGE_S3_SERVER_SIDE_ENCRYPTION",
        "STORAGE_S3_KMS_KEY_ID",
        "STORAGE_S3_ALLOW_AMBIENT_CREDENTIALS",
        "OCR_PROVIDER",
        "PDF_RASTERIZER",
    ):
        monkeypatch.delenv(key, raising=False)
    return monkeypatch


def test_valid_production_configuration_loads(production_env):
    settings = load_settings()
    assert settings.environment == "production"
    assert settings.is_production is True
    assert settings.storage_backend == "s3"
    assert settings.storage_s3_bucket == "unmist-private"
    assert settings.cors_allowed_origins == ("https://app.example.com",)
    assert settings.trusted_hosts == ("api.example.com",)


def test_production_requires_database_url(production_env):
    production_env.delenv("DATABASE_URL")
    with pytest.raises(ConfigurationError, match="DATABASE_URL is required"):
        load_settings()


def test_production_rejects_sqlite(production_env):
    production_env.setenv("DATABASE_URL", "sqlite:///./data/unmist.db")
    with pytest.raises(ConfigurationError, match="SQLite cannot be used in production"):
        load_settings()


def test_unknown_database_scheme_rejected(production_env):
    production_env.setenv("DATABASE_URL", "mysql://unmist@db/unmist")
    with pytest.raises(ConfigurationError, match="DATABASE_URL must use"):
        load_settings()


def test_production_requires_explicit_cors_origins(production_env):
    production_env.delenv("CORS_ALLOWED_ORIGINS")
    with pytest.raises(ConfigurationError, match="CORS_ALLOWED_ORIGINS"):
        load_settings()


def test_production_rejects_wildcard_cors(production_env):
    production_env.setenv("CORS_ALLOWED_ORIGINS", "https://app.example.com,*")
    with pytest.raises(ConfigurationError, match="must not contain"):
        load_settings()


def test_cors_origins_are_trimmed_and_trailing_slash_removed(production_env):
    production_env.setenv(
        "CORS_ALLOWED_ORIGINS", " https://app.example.com/ , https://admin.example.com "
    )
    settings = load_settings()
    assert settings.cors_allowed_origins == (
        "https://app.example.com",
        "https://admin.example.com",
    )


def test_production_requires_trusted_hosts(production_env):
    production_env.delenv("TRUSTED_HOSTS")
    with pytest.raises(ConfigurationError, match="TRUSTED_HOSTS"):
        load_settings()


def test_production_rejects_wildcard_trusted_hosts(production_env):
    production_env.setenv("TRUSTED_HOSTS", "*")
    with pytest.raises(ConfigurationError, match="must not contain"):
        load_settings()


def test_production_rejects_debug(production_env):
    production_env.setenv("DEBUG", "true")
    with pytest.raises(ConfigurationError, match="DEBUG must be false"):
        load_settings()


def test_production_rejects_short_secret(production_env):
    production_env.setenv("SECRET_KEY", "short")
    with pytest.raises(ConfigurationError, match="at least 32 characters"):
        load_settings()


def _template_secret(name: str) -> str:
    lines = (REPO / name).read_text(encoding="utf-8").splitlines()
    return next(line for line in lines if line.startswith("SECRET_KEY=")).split("=", 1)[1]


@pytest.mark.parametrize("template", [".env.example", ".env.production.example"])
def test_production_rejects_the_secret_shipped_in_a_template(production_env, template):
    """The repository is public, so a template value is a known signing key."""
    production_env.setenv("SECRET_KEY", _template_secret(template))
    with pytest.raises(ConfigurationError, match="long random value"):
        load_settings()


def test_production_rejects_the_development_fallback_secret(production_env):
    production_env.setenv("ENVIRONMENT", "development")
    production_env.delenv("SECRET_KEY")
    fallback = load_settings().secret_key

    production_env.setenv("ENVIRONMENT", "production")
    production_env.setenv("SECRET_KEY", fallback)
    with pytest.raises(ConfigurationError, match="long random value"):
        load_settings()


def test_code_execution_is_off_by_default(production_env):
    production_env.delenv("CODE_EXECUTION_ENABLED", raising=False)
    assert load_settings().code_execution_enabled is False


def test_production_refuses_code_execution(production_env):
    production_env.setenv("CODE_EXECUTION_ENABLED", "true")
    with pytest.raises(ConfigurationError, match="CODE_EXECUTION_ENABLED"):
        load_settings()


def test_unknown_storage_backend_rejected(production_env):
    production_env.setenv("STORAGE_BACKEND", "ftp")
    with pytest.raises(ConfigurationError, match="STORAGE_BACKEND"):
        load_settings()


def test_s3_requires_bucket(production_env):
    production_env.delenv("STORAGE_S3_BUCKET")
    production_env.delenv("STORAGE_BUCKET", raising=False)
    with pytest.raises(ConfigurationError, match="STORAGE_S3_BUCKET is required"):
        load_settings()


def test_s3_requires_region(production_env):
    production_env.delenv("STORAGE_S3_REGION")
    production_env.delenv("STORAGE_REGION", raising=False)
    with pytest.raises(ConfigurationError, match="STORAGE_S3_REGION is required"):
        load_settings()


def test_s3_credentials_must_be_supplied_together(production_env):
    production_env.delenv("STORAGE_S3_SECRET_ACCESS_KEY")
    with pytest.raises(ConfigurationError, match="must be set together"):
        load_settings()


def test_s3_credentials_required_in_production(production_env):
    production_env.delenv("STORAGE_S3_ACCESS_KEY_ID")
    production_env.delenv("STORAGE_S3_SECRET_ACCESS_KEY")
    with pytest.raises(ConfigurationError, match="supplied through secrets"):
        load_settings()


def test_s3_ambient_credentials_opt_in(production_env):
    production_env.delenv("STORAGE_S3_ACCESS_KEY_ID")
    production_env.delenv("STORAGE_S3_SECRET_ACCESS_KEY")
    production_env.setenv("STORAGE_S3_ALLOW_AMBIENT_CREDENTIALS", "true")
    assert load_settings().storage_s3_allow_ambient_credentials is True


def test_kms_key_requires_kms_encryption(production_env):
    production_env.setenv("STORAGE_S3_KMS_KEY_ID", "arn:aws:kms:example")
    with pytest.raises(ConfigurationError, match="STORAGE_S3_KMS_KEY_ID requires"):
        load_settings()


def test_invalid_sse_mode_rejected(production_env):
    production_env.setenv("STORAGE_S3_SERVER_SIDE_ENCRYPTION", "ROT13")
    with pytest.raises(ConfigurationError, match="SERVER_SIDE_ENCRYPTION"):
        load_settings()


def test_invalid_addressing_style_rejected(production_env):
    production_env.setenv("STORAGE_S3_ADDRESSING_STYLE", "weird")
    with pytest.raises(ConfigurationError, match="ADDRESSING_STYLE"):
        load_settings()


def test_local_storage_in_production_requires_explicit_directory(production_env):
    production_env.setenv("STORAGE_BACKEND", "local")
    production_env.delenv("STORAGE_LOCAL_DIR", raising=False)
    with pytest.raises(ConfigurationError, match="STORAGE_LOCAL_DIR"):
        load_settings()


def test_development_still_defaults_to_sqlite(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("SECRET_KEY", raising=False)
    settings = load_settings()
    assert settings.database_url.startswith("sqlite")
    assert settings.debug is False


def test_readiness_and_pool_settings_are_bounded(monkeypatch):
    monkeypatch.setenv("DB_POOL_SIZE", "0")
    with pytest.raises(ConfigurationError, match="DB_POOL_SIZE"):
        load_settings()
