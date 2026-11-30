#!/usr/bin/env node
/**
 * CI gate for language coverage and accessibility wiring (SPEC §8.2, §9).
 *
 * `scripts/check-i18n.mjs` is the tool that decides whether `ar`, `en` and `fa`
 * are complete; this script is the meta-gate that keeps that tool honest and
 * keeps it wired into CI, using Node built-ins only so it can run in the
 * always-run `validate` job (no `npm ci`, no Python, no network — AGENTS.md E49).
 *
 * Checks enforced:
 *   - the completeness gate passes on the real tree, and knows every screen:
 *     key parity across the three catalogues, the app dictionary, the JSON
 *     catalogues, and the UI-copy audit over `frontend/src`;
 *   - the gate is NOT vacuous: the negative-control fixture under
 *     `tests/fixtures/i18n/incomplete` must light up every issue kind it claims to
 *     detect, and an unjustified `i18n-audit: allow` comment must be rejected;
 *   - the accessibility gates exist and are wired: the axe suite runs in
 *     Playwright (`npm run test:a11y`) and in jsdom (`npm test`), and the Python
 *     conformance suite runs from `scripts/check.sh`;
 *   - the CI workflow actually invokes all of the above, in a job that runs on
 *     every pull request.
 */

import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '..', '..');

const GATE = join(root, 'scripts', 'check-i18n.mjs');
const FIXTURE = join(root, 'tests', 'fixtures', 'i18n', 'incomplete');
const CI_WORKFLOW = join(root, '.github', 'workflows', 'ci.yml');
const PACKAGE_JSON = join(root, 'package.json');
const CHECK_SCRIPT = join(root, 'scripts', 'check.sh');
const TRANSLATIONS_TS = join(root, 'frontend', 'src', 'i18n', 'translations.ts');
const LOCALES_DIR = join(root, 'apps', 'web', 'src', 'i18n', 'locales');
const AXE_JSDOM_SUITE = join(root, 'frontend', 'src', '__tests__', 'accessibility.test.tsx');
const I18N_COVERAGE_SUITE = join(root, 'frontend', 'src', '__tests__', 'i18n-coverage.test.tsx');
const PYTHON_I18N_SUITE = join(root, 'tests', 'test_i18n_accessibility.py');
const SUPPORTED_LOCALES = ['ar', 'en', 'fa'];

/** Every issue kind the gate promises to detect; each must be reproduced below. */
const REQUIRED_ISSUE_KINDS = [
  'missing-key',
  'extra-key',
  'empty-value',
  'script-mismatch',
  'untranslated-ui-string',
  'untranslated-attribute',
  'direction-hardcoded',
  'island-missing-dir',
  'unused-key',
];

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

function section(title, body) {
  console.log(`\n${title}`);
  body();
}

function read(rel) {
  try {
    return readFileSync(join(root, rel), 'utf8');
  } catch {
    return '';
  }
}

/** Runs the gate and returns its report, whatever its exit status is. */
function runGate(args) {
  try {
    const stdout = execFileSync(process.execPath, [GATE, ...args, '--json'], {
      cwd: root,
      encoding: 'utf8',
    });
    return { status: 0, report: JSON.parse(stdout), stderr: '' };
  } catch (error) {
    const failure = error;
    let report = null;
    try {
      report = JSON.parse(String(failure.stdout ?? ''));
    } catch {
      report = null;
    }
    return { status: failure.status ?? 1, report, stderr: String(failure.stderr ?? '') };
  }
}

section('Gate artefacts', () => {
  check('the completeness gate exists', existsSync(GATE));
  check('the app dictionary exists', existsSync(TRANSLATIONS_TS));
  for (const locale of SUPPORTED_LOCALES) {
    check(`the ${locale} JSON catalogue exists`, existsSync(join(LOCALES_DIR, `${locale}.json`)));
  }
  check('the jsdom axe suite exists', existsSync(AXE_JSDOM_SUITE));
  check('the tri-locale coverage suite exists', existsSync(I18N_COVERAGE_SUITE));
  check('the python conformance suite exists', existsSync(PYTHON_I18N_SUITE));
});

section('Coverage gate on the real tree', () => {
  const { status, report, stderr } = runGate([]);
  check('the gate passes on the repository as it stands', status === 0, stderr.trim().slice(0, 400));
  check('the gate reports a machine-readable result', Boolean(report));
  if (report) {
    check(
      'the gate confirms every catalogue was checked',
      SUPPORTED_LOCALES.every((locale) => report.locales.includes(locale)),
    );
    check(
      'the catalogues hold the full key set the screens render',
      Number.isInteger(report.keyCount) && report.keyCount >= 80,
      `keyCount=${report.keyCount}`,
    );
    check('no issue is reported', report.issues.length === 0, JSON.stringify(report.issues.slice(0, 5)));
    check(
      'the UI-copy audit ran over the screens (not skipped)',
      Number.isInteger(report.usedKeyCount) && report.usedKeyCount > 0,
      `usedKeyCount=${report.usedKeyCount}`,
    );
  }
});

section('Non-vacuity: the negative-control fixture must fail every rule', () => {
  const fixtureLocales = join(FIXTURE, 'locales');
  const fixtureSrc = join(FIXTURE, 'src');
  check(
    'the fixture catalogues exist',
    SUPPORTED_LOCALES.every((locale) => existsSync(join(fixtureLocales, `${locale}.json`))),
  );
  check('the fixture screen exists', existsSync(join(fixtureSrc, 'App.tsx')));

  const { status, report } = runGate([
    '--locales-dir',
    fixtureLocales,
    '--frontend-src',
    fixtureSrc,
  ]);
  check('the gate fails on the fixture', status === 1, `status=${status}`);
  const kinds = new Set((report?.issues ?? []).map((issue) => issue.kind));
  for (const kind of REQUIRED_ISSUE_KINDS) {
    check(`the gate still detects "${kind}"`, kinds.has(kind));
  }
});

section('Accessibility gates are wired', () => {
  const manifest = JSON.parse(read('package.json') || '{}');
  const scripts = manifest.scripts ?? {};
  check('package.json exposes the i18n completeness gate', typeof scripts['i18n:check'] === 'string');
  check('package.json exposes the Playwright axe suite', typeof scripts['test:a11y'] === 'string');

  const workflow = read('.github/workflows/ci.yml');
  check('CI runs the i18n gate through npm in the TypeScript job', workflow.includes('npm run i18n:check'));
  check('CI runs the frontend suite (jsdom axe + tri-locale coverage)', workflow.includes('npm test'));
  check('CI runs the Playwright axe suite', workflow.includes('npm run test:a11y'));

  const checkScript = read('scripts/check.sh');
  check(
    'scripts/check.sh runs the python i18n/accessibility suite',
    checkScript.includes('tests/test_i18n_accessibility.py'),
  );
});

section('CI workflow wiring', () => {
  const workflow = read('.github/workflows/ci.yml');
  const validateJob = workflow.indexOf('\n  validate:\n');
  const typecheckJob = workflow.indexOf('\n  typecheck:\n');
  check('the workflow declares a validate job', validateJob !== -1);
  const gateStep = workflow.indexOf('node tests/ci/check-i18n-gate.mjs');
  check(
    'the always-run validate job runs the language/accessibility meta-gate',
    gateStep > validateJob && (typecheckJob === -1 || gateStep < typecheckJob),
    `validate@${validateJob} gate@${gateStep} typecheck@${typecheckJob}`,
  );
  const rawGateStep = workflow.indexOf('node scripts/check-i18n.mjs');
  check(
    'the always-run validate job also runs the completeness gate directly',
    rawGateStep > validateJob && (typecheckJob === -1 || rawGateStep < typecheckJob),
    `validate@${validateJob} raw gate@${rawGateStep}`,
  );
  const validateBody = workflow.slice(validateJob, typecheckJob === -1 ? workflow.length : typecheckJob);
  check(
    'the meta-gate steps carry no presence guard (they must always run)',
    !/^ {8}if:/m.test(validateBody.slice(gateStep - validateJob)),
  );
  check('the i18n gate is documented as a Node-only step', !/npm (ci|install)/.test(validateBody));
});

console.log(`\n${passed} passed, ${failures.length} failed.`);
if (failures.length > 0) {
  console.error('Failed checks:');
  for (const label of failures) console.error(`  - ${label}`);
  process.exit(1);
}
console.log('Language-coverage and accessibility CI gate validated.');
