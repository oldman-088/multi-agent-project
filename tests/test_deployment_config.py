"""Static checks that deployment guidance reflects repository configuration."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPLOYMENT = (ROOT / "docs/DEPLOYMENT.md").read_text(encoding="utf-8")
CI = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
CHECK = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")
CONFIG = (ROOT / "backend/app/core/config.py").read_text(encoding="utf-8")
ALEMBIC = (ROOT / "backend/alembic/env.py").read_text(encoding="utf-8")
MAIN = (ROOT / "backend/app/main.py").read_text(encoding="utf-8")


def test_documented_ci_and_quality_gates_exist() -> None:
    assert "validate:" in CI and "typecheck:" in CI and "check:" in CI and "e2e:" in CI
    assert "bash scripts/check.sh" in CI
    assert "ruff check" in CHECK and "mypy" in CHECK and "pytest" in CHECK
    assert "CI الأخضر للرأس" in DEPLOYMENT
    assert "bash scripts/check.sh" in DEPLOYMENT


def test_secret_and_environment_guidance_matches_settings() -> None:
    for name in ("NEXUS_JWT_SECRET", "NEXUS_ENCRYPTION_KEY", "NEXUS_DATABASE_URL"):
        assert name in CONFIG
        assert name in DEPLOYMENT
    assert "NEXUS_ALLOWED_ORIGINS" in CONFIG
    assert "NEXUS_ENV" in CONFIG
    assert "مدير أسرار" in DEPLOYMENT
    assert "لا تستخدم القيم الافتراضية" in DEPLOYMENT


def test_migration_and_health_instructions_match_implementation() -> None:
    assert "NEXUS_DATABASE_URL" in ALEMBIC
    assert "upgrade head" in DEPLOYMENT
    assert "downgrade -1" in DEPLOYMENT
    assert "downgrade -1" in DEPLOYMENT
    assert '"/api/health"' in MAIN
    assert "/api/health" in DEPLOYMENT
    assert '"database": "ok"' in MAIN
    assert "استعادة" in DEPLOYMENT


def test_tls_and_persistence_are_not_misrepresented_as_shipped() -> None:
    assert "TLS" in DEPLOYMENT
    assert "Secure" in DEPLOYMENT
    assert "غير مُهيأ" in DEPLOYMENT or "غير مهيأ" in DEPLOYMENT
    assert "غير موجود" in DEPLOYMENT
    assert "volume" in DEPLOYMENT or "مسار بيانات" in DEPLOYMENT
    # The application does not currently set Secure on its session cookie.
    auth = (ROOT / "backend/app/api/routes_auth.py").read_text(encoding="utf-8")
    assert "httponly=True" in auth
    cookie_block = auth.split("response.set_cookie(", 1)[1].split(")", 1)[0]
    assert "secure=True" not in cookie_block
    assert "Secure" in DEPLOYMENT and "لا يضع" in DEPLOYMENT
