"""Guard the PostgreSQL backup/restore and TLS smoke test wiring."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check-production-smoke.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def test_production_smoke_exercises_real_postgres_dump_and_restore() -> None:
    script = SCRIPT.read_text(encoding="utf-8")
    assert "pg_dump -U nexus -Fc nexus" in script
    assert 'pg_restore -U nexus -d "$restore_db"' in script
    assert "INSERT INTO organizations" in script
    assert "SELECT count(*) FROM organizations WHERE id = '$marker'" in script
    assert '[[ "$restored" == "1" ]]' in script
    assert (
        'docker compose run --rm --no-deps -e NEXUS_DATABASE_URL="$restore_url" backend true'
        in script
    )
    assert "SELECT version_num FROM alembic_version" in script
    assert '[[ "$restored_after_migration" == "1" ]]' in script


def test_production_smoke_checks_tls_to_real_health_endpoint() -> None:
    script = SCRIPT.read_text(encoding="utf-8")
    assert "openssl req -x509" in script
    assert "listen 443 ssl" in script
    assert "https://127.0.0.1:8443/api/health" in script
    assert 'health.get("database") == "ok"' in script


def test_production_smoke_is_run_after_compose_stack_is_ready() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "name: Exercise PostgreSQL backup/restore and TLS reverse proxy" in workflow
    assert "run: bash scripts/check-production-smoke.sh" in workflow
    assert workflow.index('wait_healthy "${service}"') < workflow.index(
        "run: bash scripts/check-production-smoke.sh"
    )
