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
  if command -v node >/dev/null 2>&1; then
    run "userscript bundle build" node integrations/userscript/src/build.mjs
  else
    echo "── skipping the userscript bundle build (node is not installed) ──"
  fi
  # `"$PYTHON" -m pytest` (not a bare `pytest`) so a venv without console scripts or a
  # host interpreter still runs the gate; `backend/app/orchestrator/qa.py` normalises
  # both forms when it mirrors these targets for the QA wrapper.
  run "pytest (orchestrator + acceptance + spec/deployment + bridge + black-box compliance + userscript contract)" "$PYTHON" -m pytest tests/orchestrator tests/acceptance tests/test_spec_conformance.py tests/test_spec_compliance.py tests/test_deployment_config.py tests/test_browser_bridge_app.py tests/test_userscript_bundle.py -q
fi

echo "CHECK PASSED"
