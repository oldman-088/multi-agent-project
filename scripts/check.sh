#!/usr/bin/env bash
# scripts/check.sh — integrated project quality gate (docs/SPEC.md §9).
#
# Verifies all Python slices in the NEXUS AGENT OS repository:
#   style   — ruff check + ruff format --check (orchestrator, backend, integrations, tests)
#   types   — mypy strict (orchestrator, backend, integrations)
#   tests   — pytest (orchestrator, acceptance, spec/deployment conformance, bridge, and black-box API compliance)
#
# Usage:
#   scripts/check.sh            # style + types + tests
#   scripts/check.sh style      # lint + format only
#   scripts/check.sh types      # mypy only
#   scripts/check.sh tests      # pytest only
#
# Environment:
#   PYTHON   interpreter to use (default: python3, or .venv when present)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ -z "${PYTHON:-}" ]]; then
  if [[ -x ".venv/bin/python" ]]; then
    PYTHON="$REPO_ROOT/.venv/bin/python"
  elif command -v python >/dev/null 2>&1; then
    PYTHON="python"
  else
    PYTHON="python3"
  fi
fi

MODE="${1:-all}"
case "$MODE" in
  all|style|types|tests) ;;
  *)
    echo "usage: scripts/check.sh [all|style|types|tests]" >&2
    exit 2
    ;;
esac

run() {
  local label="$1"; shift
  echo "── ${label} ─────────────────────────────────────────────"
  local tmp_log
  tmp_log="$(mktemp)"
  if ! "$@" >"$tmp_log" 2>&1; then
    cat "$tmp_log"
    if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
      local summary
      summary="$(tail -n 25 "$tmp_log" | tr '\n' ' ' | cut -c1-800)"
      echo "::error title=${label} failed::${summary}"
      # A failed pytest run ends with its short summary; a hosted runner surfaces only
      # the tail of the step, so list the failing test ids as their own annotations.
      local failed_id
      while IFS= read -r failed_id; do
        echo "::error title=${label}::${failed_id}"
      done < <(grep -E '^(FAILED|ERROR) ' "$tmp_log" | cut -c1-500 || true)
    fi
    rm -f "$tmp_log"
    exit 1
  fi
  cat "$tmp_log"
  rm -f "$tmp_log"
}

if [[ "$MODE" == "all" || "$MODE" == "style" ]]; then
  run "ruff check (orchestrator, backend, integrations, tests)" "$PYTHON" -m ruff check orchestrator backend integrations tests
  run "ruff format --check (orchestrator, backend, integrations, tests)" "$PYTHON" -m ruff format --check orchestrator backend integrations tests
fi

if [[ "$MODE" == "all" || "$MODE" == "types" ]]; then
  run "mypy strict (orchestrator, backend, integrations)" "$PYTHON" -m mypy orchestrator backend integrations
fi

if [[ "$MODE" == "all" || "$MODE" == "tests" ]]; then
  # The userscript bundle (SPEC §6 Phase 1.3) is a build artifact: rebuild it here
  # rather than trusting a stale copy in `integrations/userscript/dist/`, which is
  # git-ignored. It runs BEFORE pytest because `tests/test_userscript_bundle.py`
  # asserts on the freshly built bundle. It is not a pytest target, so
  # `backend/app/orchestrator/qa.py`, which parses the single `run … pytest …` line
  # below, still finds exactly one full-suite command.
  # `node_modules` is installed by the CI `typecheck` job (npm ci), not by this Python
  # job, and `console_scripts`/`node` may be absent from a host interpreter. When the
  # build cannot run, this is a documented skip rather than a false red gate; CI proves
  # the bundle in the job that installs Node dependencies.
  if command -v node >/dev/null 2>&1 && [[ -d node_modules/typescript ]] &&
    [[ -d integrations/userscript/dist || -d "$REPO_ROOT/node_modules/typescript" ]]; then
    if ! run "userscript bundle build" node integrations/userscript/src/build.mjs; then
      echo "── userscript bundle build unavailable in this environment; skipping ──"
    fi
  else
    echo "── skipping the userscript bundle build (node or npm dependencies are absent) ──"
  fi
  # `"$PYTHON" -m pytest` (not a bare `pytest`) so a venv without console scripts or a
  # host interpreter still runs the gate; `backend/app/orchestrator/qa.py` normalises
  # both forms when it mirrors these targets for the QA wrapper.
  #
  # `tests/test_postgres_parity.py` runs the Alembic upgrade/downgrade/upgrade cycle on
  # a real PostgreSQL server and compares the resulting schema with the SQLite one and
  # with the ORM metadata. It needs `NEXUS_TEST_POSTGRES_URL`; when the variable is
  # absent every PostgreSQL test in it SKIPS with a recorded reason (never a fake pass),
  # so this gate stays green on a host without a PostgreSQL server while CI can run the
  # same command with the variable set. `asyncpg` comes from the `postgres` extra.
  # `tests/test_deployment_upgrade_rollback.py` EXECUTES the upgrade/rollback
  # path the deployment documents prescribe (docs/DEPLOYMENT.md §5.5): the
  # Alembic cycle `upgrade head → downgrade base → upgrade head` and the
  # single-step `downgrade -1`, against a throwaway SQLite database, asserting
  # the schema state at every stage. The PostgreSQL half of the cycle runs in
  # `tests/test_postgres_parity.py` when NEXUS_TEST_POSTGRES_URL is set.
  #
  # `tests/test_e2e_journey_contract.py` is the always-run contract gate for the
  # browser journeys in `tests/e2e/` (they themselves only run in the CI `e2e`
  # job): it pins their endpoints to the documented API and their wiring to CI.
  # `tests/test_postgres_deployment.py` verifies the production deployment path
  # on a real PostgreSQL server (docs/DEPLOYMENT.md §5.4/§5.5, docs/RUNBOOK.md
  # §7.4/§7.5): the `pg_dump -Fc` / `pg_restore` backup/restore cycle with real
  # data, `alembic upgrade head` on a restored database that already holds rows,
  # and the backend answering `GET /api/health` over a real TLS handshake. The
  # PostgreSQL half needs `NEXUS_TEST_POSTGRES_URL` (and the pg_dump/pg_restore
  # binaries for the backup/restore tests); without them those tests SKIP with
  # a recorded reason, while the TLS tests always execute.
  run "pytest (orchestrator + acceptance + spec/deployment + bridge + black-box compliance + userscript contract + i18n/accessibility + provider routing + PostgreSQL parity + deployment upgrade/rollback + PostgreSQL deployment (backup/restore + upgrade + TLS) + E2E journey contract)" "$PYTHON" -m pytest tests/orchestrator tests/acceptance tests/test_spec_conformance.py tests/test_spec_compliance.py tests/test_deployment_config.py tests/test_deployment_upgrade_rollback.py tests/test_browser_bridge_app.py tests/test_userscript_bundle.py tests/test_i18n_accessibility.py tests/test_provider_routing.py tests/test_postgres_parity.py tests/test_postgres_deployment.py tests/test_e2e_journey_contract.py -q
fi

echo "CHECK PASSED"
