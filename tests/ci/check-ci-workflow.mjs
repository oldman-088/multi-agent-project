#!/usr/bin/env node
/**
 * Automated test for the CI workflow configuration.
 *
 * Validates `.github/workflows/ci.yml` so the E2E pull request's CI contract is
 * enforced by a real, runnable check rather than by eyeballing the YAML. It runs
 * in the `validate` job of the same workflow (and locally with `node`), using
 * only Node built-ins — no extra dependencies.
 *
 * Checks enforced:
 *   - the workflow file exists and declares name `ci`;
 *   - it is triggered on push and pull_request (so PR heads get a check);
 *   - it sets up both runtimes (Node and Python) and installs dependencies;
 *   - it runs the project check script (scripts/check.sh);
 *   - it has a TypeScript type-check job;
 *   - it has an E2E job that starts a local frontend + backend and runs
 *     Playwright against them;
 *   - the always-run `validate` job gates operations docs, the required
 *     SPEC §11 documentation slice and the progress report, and `docs/**`
 *     is part of trigger paths;
 *   - every slice-presence guard is a valid GitHub Actions expression placed on
 *     the step that needs the slice (never on a job-level `if`).
 */

import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const workflowPath = join(here, '..', '..', '.github', 'workflows', 'ci.yml');

let passed = 0;
const failures = [];

function check(label, condition, detail = '') {
  if (condition) {
    passed += 1;
    console.log(`  ✅ ${label}`);
  } else {
    failures.push(label);
    console.log(`  ❌ ${label}${detail ? ` — ${detail}` : ''}`);
  }
}

function has(content, needle) {
  return content.includes(needle);
}

function section(name, body) {
  console.log(`\n${name}`);
  body();
}

let content;
try {
  content = readFileSync(workflowPath, 'utf8');
} catch (err) {
  console.error(`Cannot read ${workflowPath}: ${err.message}`);
  process.exit(1);
}

section('Workflow file', () => {
  check('ci.yml is non-empty', content.trim().length > 0);
  check('declares name: ci', /^name:\s*ci\s*$/m.test(content));
});

section('Triggers', () => {
  check('triggers on push', /^on:\s*$/m.test(content) && has(content, 'push:'));
  check('triggers on pull_request', has(content, 'pull_request:'));
  check('allows manual dispatch', has(content, 'workflow_dispatch:'));
});

section('Environment + dependencies', () => {
  check('sets up Node', has(content, 'actions/setup-node@v4'));
  check('sets up Python', has(content, 'actions/setup-python@v5'));
  check('installs Node dependencies (npm ci)', has(content, 'npm ci'));
  check('installs backend dependencies (pip install)', has(content, 'pip install'));
});

section('Check script', () => {
  check('runs the project check script (scripts/check.sh)', has(content, 'scripts/check.sh'));
});

section('Operations-documentation gate', () => {
  // docs/RUNBOOK.md and docs/DELIVERY.md are kept honest by tests/ci/
  // check-delivery-docs.mjs. That gate must stay wired into the ALWAYS-RUN
  // `validate` job (which installs nothing), so a docs-only pull request can
  // never merge with a runbook that drifted from the configuration.
  check(
    'runs the runbook/delivery documentation validator',
    has(content, 'node tests/ci/check-delivery-docs.mjs')
  );
  check(
    'runs the SPEC §11 required-documents validator',
    has(content, 'node tests/ci/check-required-docs.mjs')
  );
  check(
    'runs the progress-report validator (numbers recomputed from the status docs)',
    has(content, 'node tests/ci/check-progress-report.mjs')
  );
  check('triggers on documentation changes', has(content, '"docs/**"'));
  const docsGate = content.indexOf('node tests/ci/check-delivery-docs.mjs');
  const progressGate = content.indexOf('node tests/ci/check-progress-report.mjs');
  const validateJob = content.indexOf('\n  validate:\n');
  const typecheckJob = content.indexOf('\n  typecheck:\n');
  check(
    'the documentation gate lives in the always-run validate job (before typecheck)',
    docsGate > validateJob && (typecheckJob === -1 || docsGate < typecheckJob),
    `validate@${validateJob} docsStep@${docsGate} typecheck@${typecheckJob}`
  );
  check(
    'the progress-report gate lives in the always-run validate job (before typecheck)',
    progressGate > validateJob && (typecheckJob === -1 || progressGate < typecheckJob),
    `validate@${validateJob} progressStep@${progressGate} typecheck@${typecheckJob}`
  );
  // The validate job must not be gated on any hashFiles/slice condition: it is
  // the job the documentation contract depends on.
  const validateBody = content.slice(
    validateJob,
    typecheckJob === -1 ? content.length : typecheckJob
  );
  check(
    'the validate job itself runs unconditionally (no job/step presence guard)',
    !/^ {4}if:/m.test(validateBody) && !/^ {8}if:/m.test(validateBody)
  );
});

section('Language coverage and accessibility gate', () => {
  // SPEC §8.2 and §9: tri-locale completeness, RTL correctness and axe
  // accessibility are product requirements, so their gates must run on every
  // pull request — including a documentation-only one. They live in the
  // always-run `validate` job (Node built-ins only, no dependency to miss) and
  // are cross-checked by their own meta-gate.
  const i18nGate = content.indexOf('node scripts/check-i18n.mjs');
  const metaGate = content.indexOf('node tests/ci/check-i18n-gate.mjs');
  const validateJob = content.indexOf('\n  validate:\n');
  const typecheckJob = content.indexOf('\n  typecheck:\n');
  check('runs the tri-locale and UI-copy completeness gate', i18nGate !== -1);
  check('runs the language-coverage/accessibility CI meta-gate', metaGate !== -1);
  check(
    'both language gates live in the always-run validate job (before typecheck)',
    i18nGate > validateJob &&
      metaGate > validateJob &&
      (typecheckJob === -1 || (i18nGate < typecheckJob && metaGate < typecheckJob)),
    `validate@${validateJob} i18n@${i18nGate} meta@${metaGate} typecheck@${typecheckJob}`
  );
  check(
    'the completeness gate also runs through npm in the TypeScript job',
    has(content, 'npm run i18n:check')
  );
  check(
    'the frontend suite (jsdom axe + tri-locale coverage) runs in CI',
    has(content, 'npm test')
  );
  check('the Playwright axe/RTL suite runs in CI', has(content, 'npm run test:a11y'));
  check(
    'the python i18n/accessibility conformance suite runs through the check script',
    has(content, 'scripts/check.sh')
  );
  // The language gates use Node built-ins only, so the validate job must not
  // grow an install step that could fail for a missing package (AGENTS.md E49).
  const validateBody = content.slice(
    validateJob,
    typecheckJob === -1 ? content.length : typecheckJob
  );
  check('the validate job still installs no dependencies', !/npm (ci|install)/.test(validateBody));
});

section('TypeScript gate', () => {
  check('has a typecheck job', /^  typecheck:\s*$/m.test(content));
  check('runs a TypeScript type check (tsc --noEmit)', has(content, 'tsc --noEmit'));
});

section('E2E gate', () => {
  check('has an e2e job', /^  e2e:\s*$/m.test(content));
  check('installs Playwright browsers', has(content, 'playwright install'));
  check('starts the backend locally (uvicorn)', has(content, 'uvicorn backend.app.main:app'));
  check(
    'starts a local frontend dev server',
    has(content, 'start:frontend') || has(content, 'npm run "$frontend_script"')
  );
  check('waits for a health endpoint', has(content, 'wait_http'));
  check('runs the Playwright suite', has(content, 'npx playwright test'));
  check(
    'runs E2E against a configurable base URL',
    has(content, 'PLAYWRIGHT_BASE_URL') && has(content, 'API_BASE_URL')
  );
});

section('Accessibility + RTL/LTR gate', () => {
  // The axe and RTL/LTR screenshot gate must be its own scheduled CI job, not a
  // line buried in the E2E script: an accessibility regression has to turn a job
  // named after it red, and the static baseline inventory must run even when the
  // browser job is skipped (no frontend browser available).
  check('has a dedicated a11y job', /^ {2}a11y:\s*$/m.test(content));
  check('runs the a11y suite (npm run test:a11y)', has(content, 'npm run test:a11y'));
  check(
    'runs the dependency-free RTL/LTR baseline inventory check',
    has(content, 'node tests/ci/check-a11y-snapshots.mjs')
  );
  check(
    'installs Chromium for the axe and screenshot suite',
    /playwright install[^\n]*chromium/.test(content)
  );
  check(
    'uploads the fresh RTL/LTR captures and the accessibility report',
    has(content, 'actions/upload-artifact@v4') && has(content, 'a11y-rtl-screenshots')
  );

  // The inventory check also runs in the always-on `validate` job, so a docs-only
  // or backend-only pull request still verifies the committed baselines.
  const validateJob = content.indexOf('\n  validate:\n');
  const typecheckJob = content.indexOf('\n  typecheck:\n');
  const inventoryStep = content.indexOf('node tests/ci/check-a11y-snapshots.mjs');
  check(
    'the baseline inventory check lives in the always-run validate job too',
    inventoryStep > validateJob && inventoryStep < typecheckJob,
    `validate@${validateJob} inventory@${inventoryStep} typecheck@${typecheckJob}`
  );

  // The a11y job must not depend on the backend: its fixtures are mocked in the
  // suite, so a red result is an accessibility/RTL defect and never a missing
  // service. Guard against a future edit reintroducing a backend service block.
  const a11yStart = content.indexOf('\n  a11y:\n');
  const containersStart = content.indexOf('\n  containers:\n');
  const a11yBody = content.slice(a11yStart, containersStart === -1 ? content.length : containersStart);
  check('the a11y job runs in isolation from the backend (no services block)',
    a11yStart !== -1 && !/^\s{4}services:/m.test(a11yBody));
  check('the a11y job keeps hashFiles guards at the step level',
    /^\s{8}if: \$\{\{ hashFiles\('tests\/a11y\/\*\*'\)/m.test(a11yBody) &&
      !/^\s{4}if:/m.test(a11yBody));
});

section('Safety', () => {
  // The workflow must never carry a real credential. CI-only throwaway values
  // for the two secrets the backend needs are allowed; flag obvious real keys.
  check(
    'does not hard-code a GitHub token',
    !/gh[pousr]_[A-Za-z0-9]{20,}/.test(content) && !/github_token:\s*[A-Za-z0-9]/.test(content)
  );
  check('does not commit a .env file', !/^\s*\.env\s*$/m.test(content));
});

section('Presence guards (step-level only)', () => {
  // Two constructs make GitHub reject the ENTIRE workflow file at parse time
  // ("workflow file issue", zero jobs created):
  //   1. a bare shell file test in `if:` (`if: -f <file>`) — not a valid
  //      GitHub Actions expression at all;
  //   2. `hashFiles(...)` in a JOB-level `if:` — `hashFiles()` is only
  //      available in STEP-level conditions, so it must never appear on a
  //      job `if:`. It IS valid on a step `if:`, after checkout.
  // Both are caught here so the workflow can never silently produce a red
  // run with no jobs.
  check(
    'does not use the invalid `if: -f <file>` shell test',
    !/^\s*if:\s*-f\s/m.test(content)
  );
  // Job-level keys are indented 4 spaces in this file; step keys 8 spaces.
  check(
    'does not use hashFiles in a job-level if (invalid, rejects the whole file)',
    !/^ {4}if:.*hashFiles\(/m.test(content)
  );
  check(
    'keeps hashFiles guards at the step level',
    (/^ {8}if:.*hashFiles\(/m.test(content) &&
      (content.match(/^ {8}if:.*hashFiles\(/gm) || []).length >= 3)
  );
  check(
    'gates the TypeScript job on tsconfig.json at step level',
    /^ {8}if:.*hashFiles\('tsconfig\.json'\)/m.test(content)
  );
  check(
    'gates the check-script job on scripts/check.sh at step level',
    /^ {8}if:.*hashFiles\('scripts\/check\.sh'\)/m.test(content)
  );
  check(
    'gates the E2E job on a detect step output (no job-level if)',
    has(content, 'steps.detect.outputs.frontend_present')
  );
});

console.log(`\n${passed} passed, ${failures.length} failed.`);
if (failures.length > 0) {
  console.error('Failed checks:');
  for (const f of failures) console.error(`  - ${f}`);
  process.exit(1);
}
console.log('CI workflow validation passed.');
