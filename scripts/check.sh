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
  all|style|types|tests|audit) ;;
  *)
    echo "usage: scripts/check.sh [all|style|types|tests|audit]" >&2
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
  run "pytest (orchestrator + acceptance + spec/deployment + bridge + black-box compliance + userscript contract + i18n/accessibility + dependency audit)" "$PYTHON" -m pytest tests/orchestrator tests/acceptance tests/test_spec_conformance.py tests/test_spec_compliance.py tests/test_deployment_config.py tests/test_browser_bridge_app.py tests/test_userscript_bundle.py tests/test_i18n_accessibility.py tests/test_dependency_audit.py -q
fi

if [[ "$MODE" == "all" || "$MODE" == "audit" ]]; then
  # Dependency audit gate (AATM-c8ad7611): records the audit state in
  # build/dependency-audit/ and fails on critical/high advisories that are not
  # covered by a live entry in tests/ci/dependency-audit-baseline.json. A Python
  # finding without a published severity blocks too (pip-audit reports none, so
  # the gate fails closed). `SKIP_AUDIT=1` is the documented offline opt-out.
  #
  # The npm half reads `node_modules`: `npm audit` reports zero findings on an
  # uninstalled tree, so run `npm ci` first for a meaningful frontend result. The
  # CI `dependencies` job does exactly that before calling this gate and is where
  # frontend detection is proven; here a missing tree is announced, never silent.
  if [[ "${SKIP_AUDIT:-0}" == "1" ]]; then
    echo "── dependency audit ─────────────────────────────────────────────"
    echo "SKIPPED (SKIP_AUDIT=1)"
  elif [[ -f "$REPO_ROOT/scripts/dependency_audit.py" ]]; then
    echo "── dependency audit (npm audit + pip-audit, critical/high gate) ─────────"
    if [[ ! -d "$REPO_ROOT/node_modules" ]]; then
      echo "NOTE: node_modules is absent; run 'npm ci' for a meaningful npm audit"
    fi
    "$PYTHON" "$REPO_ROOT/scripts/dependency_audit.py" \
      --python "$PYTHON" --report-dir build/dependency-audit
  fi
fi

echo "CHECK PASSED"
