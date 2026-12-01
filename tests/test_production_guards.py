"""Production guards for the NEXUS AGENT OS backend.

Covers:
* ``backend/app/core/config.py`` — rejecting development-default JWT/encryption
  secrets when ``NEXUS_ENV=production``.
* ``backend/app/main.py`` — the startup barrier that refuses to build a
  production app with those defaults.
* ``backend/app/api/routes_auth.py`` — the environment-tuned ``Secure`` flag on
  the session cookie set by ``_set_session_cookie``.
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from fastapi import Response

from backend.app.api.routes_auth import _set_session_cookie
from backend.app.core.config import (
    _DEV_ENCRYPTION_KEY,
    _DEV_JWT_SECRET,
    Settings,
    assert_production_secrets,
    get_settings,
)
from backend.app.main import create_app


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
        assert settings.jwt_secret == _DEV_JWT_SECRET


def test_assert_production_secrets_is_noop_outside_production() -> None:
    settings = Settings(
        env="development",
        jwt_secret=_DEV_JWT_SECRET,
        encryption_key=_DEV_ENCRYPTION_KEY,
    )
    assert_production_secrets(settings)  # must not raise


def test_create_app_raises_in_production_with_default_secrets() -> None:
    bad_settings = Settings(
        env="production",
        jwt_secret=_DEV_JWT_SECRET,
        encryption_key="strong-encryption-seed",
    )
    with pytest.raises(RuntimeError):
        create_app(settings=bad_settings)


def test_create_app_builds_in_production_with_strong_secrets() -> None:
    good_settings = Settings(
        env="production",
        jwt_secret="strong-jwt-secret",
        encryption_key="strong-encryption-seed",
    )
    app = create_app(settings=good_settings)
    assert app.state.settings.env == "production"


def test_set_session_cookie_sets_secure_in_production() -> None:
    settings = Settings(
        env="production",
        jwt_secret="strong-jwt-secret",
        encryption_key="strong-encryption-seed",
    )
    with patch("backend.app.api.routes_auth.get_settings", return_value=settings):
        response = Response()
        _set_session_cookie(response, "session-token")
        header = response.headers.get("set-cookie", "")
        assert "secure" in header.lower()


def test_set_session_cookie_omits_secure_in_development() -> None:
    settings = Settings(
        env="development",
        jwt_secret=_DEV_JWT_SECRET,
        encryption_key=_DEV_ENCRYPTION_KEY,
    )
    with patch("backend.app.api.routes_auth.get_settings", return_value=settings):
        response = Response()
        _set_session_cookie(response, "session-token")
        header = response.headers.get("set-cookie", "")
        assert "secure" not in header.lower()
