"""Production configuration guards for ``backend/app/core/config.py``.

Verifies that production refuses development-default JWT/encryption secrets,
that development keeps working with the ephemeral defaults, and that the
settings defaults are not live secret values.
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from backend.app.core.config import (
    _DEV_ENCRYPTION_KEY,
    _DEV_JWT_SECRET,
    Settings,
    assert_production_secrets,
    get_settings,
)


def _production_env(*, jwt_secret: str, encryption_key: str) -> dict[str, str]:
    return {
        "NEXUS_ENV": "production",
        "NEXUS_JWT_SECRET": jwt_secret,
        "NEXUS_ENCRYPTION_KEY": encryption_key,
        "NEXUS_DATABASE_URL": "sqlite+aiosqlite:///:memory:",
    }


def test_production_rejects_default_jwt_secret() -> None:
    with patch.dict(
        os.environ,
        _production_env(jwt_secret=_DEV_JWT_SECRET, encryption_key="strong-encryption-seed"),
        clear=True,
    ):
        with pytest.raises(RuntimeError):
            get_settings()


def test_production_rejects_default_encryption_key() -> None:
    with patch.dict(
        os.environ,
        _production_env(jwt_secret="strong-jwt-secret", encryption_key=_DEV_ENCRYPTION_KEY),
        clear=True,
    ):
        with pytest.raises(RuntimeError):
            get_settings()


def test_production_rejects_both_defaults() -> None:
    with patch.dict(
        os.environ,
        _production_env(jwt_secret=_DEV_JWT_SECRET, encryption_key=_DEV_ENCRYPTION_KEY),
        clear=True,
    ):
        with pytest.raises(RuntimeError):
            get_settings()


def test_production_accepts_strong_secrets() -> None:
    with patch.dict(
        os.environ,
        _production_env(jwt_secret="strong-jwt-secret", encryption_key="strong-encryption-seed"),
        clear=True,
    ):
        settings = get_settings()
        assert settings.env == "production"


def test_development_allows_defaults() -> None:
    with patch.dict(
        os.environ,
        {"NEXUS_ENV": "development", "NEXUS_JWT_SECRET": _DEV_JWT_SECRET},
        clear=True,
    ):
        settings = get_settings()
        assert settings.env == "development"


def test_defaults_are_not_live_secrets() -> None:
    """The development fallback values are ephemeral placeholders, not live credentials."""
    assert _DEV_JWT_SECRET == "nexus-local-dev-ephemeral-jwt-key"
    assert _DEV_ENCRYPTION_KEY == "nexus-local-dev-ephemeral-encryption-seed"


def test_assert_production_secrets_noop_outside_production() -> None:
    settings = Settings(
        env="development",
        jwt_secret=_DEV_JWT_SECRET,
        encryption_key=_DEV_ENCRYPTION_KEY,
    )
    assert_production_secrets(settings)  # must not raise
