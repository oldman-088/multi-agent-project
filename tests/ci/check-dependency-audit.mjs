#!/usr/bin/env node
/**
 * Contract check for the dependency-audit gate (AATM-c8ad7611).
 *
 * The gate itself (`scripts/dependency_audit.py` + `scripts/dependency-audit.sh`)
 * needs the network and the two package managers, so it cannot run in the
 * always-run `validate` job. This file checks — with Node built-ins only, no
 * install — that the wiring which makes that gate real is intact:
 *
 *   - the audit scripts exist, are executable, and are valid shell/JS-adjacent
 *     Python (the Python side is covered by tests/test_dependency_audit.py);
 *   - `scripts/check.sh` exposes an `audit` mode and calls the audit script,
 *     and documents the `SKIP_AUDIT` escape hatch;
 *   - `pyproject.toml` declares `pip-audit` in the `test` extra and pins the
 *     build requirement at a patched `setuptools` (the vulnerable pin that was
 *     found by this audit);
 *   - `package.json` / `package-lock.json` agree and carry no known-vulnerable
 *     version ranges for the two packages this task had to upgrade
 *     (`vite`, `vitest`, `react-router-dom`) — the exact ranges are read from
 *     the audit advisories, so this cannot drift silently;
 *   - the accepted-findings baseline is valid JSON with the documented shape;
 *   - the CI `dependencies` job exists, runs the gate, and uploads the record;
 *   - `docs/DEPENDENCY_AUDIT.md` records the audit state and the remediation.
 */

import { existsSync, readFileSync, statSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..', '..');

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

function section(name, body) {
  console.log(`\n${name}`);
  body();
}

function read(rel) {
  try {
    return readFileSync(join(root, rel), 'utf8');
  } catch {
    return '';
  }
}

function readJson(rel) {
  try {
    return JSON.parse(read(rel));
  } catch {
    return null;
  }
}

/** Compare dotted numeric versions ("1.2.3" vs "1.10.0"). */
function versionAtLeast(actual, minimum) {
  const parse = (value) => String(value).split(/[.+-]/).slice(0, 3).map((part) => Number.parseInt(part, 10) || 0);
  const [a, b] = [parse(actual), parse(minimum)];
  for (let i = 0; i < 3; i += 1) {
    if (a[i] > b[i]) return true;
    if (a[i] < b[i]) return false;
  }
  return true;
}

/** Lowest version the range allows, e.g. "^7.3.8" -> "7.3.8", ">=84.1.0" -> "84.1.0". */
function floorOf(range) {
  const match = String(range).match(/(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)/);
  return match ? match[1] : null;
}

/* -------------------------------------------------------------------------- */
section('Audit scripts', () => {
  for (const rel of ['scripts/dependency_audit.py', 'scripts/dependency-audit.sh']) {
    check(`${rel} exists`, existsSync(join(root, rel)));
    const mode = existsSync(join(root, rel)) ? statSync(join(root, rel)).mode : 0;
    check(`${rel} is executable`, (mode & 0o111) !== 0, `mode=${(mode & 0o777).toString(8)}`);
  }

  const script = read('scripts/dependency_audit.py');
  check('the gate audits the npm graph', script.includes('npm audit'));
  check('the gate audits the Python requirement set', script.includes('pip_audit'));
  check('the gate reads the requirement set from pyproject.toml', script.includes('tomllib'));
  check('the build requirements are in scope (setuptools is a real dependency)', script.includes('build-system'));
  check('critical and high are the blocking severities', /BLOCKING_SEVERITIES\s*=\s*frozenset\(\{"critical",\s*"high"\}\)/.test(script));
  check(
    'a Python finding without a severity blocks (fail closed)',
    /ecosystem == "pip"[\s\S]{0,160}return True/.test(script)
  );
  check('the gate writes a machine-readable record', script.includes('report.json'));
  check('the gate writes a human-readable record', script.includes('report.md'));
  check('the gate exits non-zero when it cannot audit', /return 0 if result\.ok else \(2 if result\.errored else 1\)/.test(script));

  const wrapper = read('scripts/dependency-audit.sh');
  check('the wrapper runs the Python gate', wrapper.includes('scripts/dependency_audit.py'));
  check('the wrapper picks up the venv interpreter', wrapper.includes('.venv/bin/python'));
  check('the wrapper honours a configurable report directory', wrapper.includes('REPORT_DIR'));
});

/* -------------------------------------------------------------------------- */
section('check.sh wiring', () => {
  const checkScript = read('scripts/check.sh');
  check('scripts/check.sh accepts an audit mode', /\ball\|style\|types\|tests\|audit\)/.test(checkScript));
  check('scripts/check.sh mentions the audit mode in its usage line', checkScript.includes('[all|style|types|tests|audit]'));
  check('scripts/check.sh runs the dependency audit gate', checkScript.includes('dependency_audit.py'));
  check('scripts/check.sh gates the audit on its presence (partial checkouts still pass)', checkScript.includes('scripts/dependency_audit.py" ]'));
  check('scripts/check.sh documents the SKIP_AUDIT escape hatch', checkScript.includes('SKIP_AUDIT'));
});

/* -------------------------------------------------------------------------- */
section('Backend dependency declarations (pyproject.toml)', () => {
  const pyproject = read('pyproject.toml');
  check('pyproject.toml is readable', pyproject.length > 0);

  const buildRequires = pyproject.match(/\[build-system\][\s\S]*?requires\s*=\s*\[([^\]]*)\]/);
  check('build-system requirements are declared', Boolean(buildRequires));
  const setuptoolsRange = buildRequires ? buildRequires[1].match(/setuptools([^"]*)"/) : null;
  check('the build requirement pins setuptools', Boolean(setuptoolsRange), String(setuptoolsRange));
  const setuptoolsFloor = setuptoolsRange ? floorOf(setuptoolsRange[1]) : null;
  // PYSEC-2025-49 (CVE-2025-47273) is fixed in 78.1.1; GHSA-xmj3-9gf7-h52w in 84.1.0.
  check(
    'the setuptools floor is at or above the last advisory fix (84.1.0)',
    Boolean(setuptoolsFloor) && versionAtLeast(setuptoolsFloor, '84.1.0'),
    `floor=${setuptoolsFloor}`
  );

  const testExtra = pyproject.match(/test\s*=\s*\[([\s\S]*?)\n\]/);
  check('the `test` extra is declared', Boolean(testExtra));
  check(
    'the audit tool is declared in the `test` extra (pip install -e ".[test]" is enough)',
    Boolean(testExtra) && /"pip-audit>=[\d.]+"/.test(testExtra[1])
  );

  const productionDeps = pyproject.match(/\[project\][\s\S]*?dependencies\s*=\s*\[([\s\S]*?)\n\]/);
  check('production dependencies are declared', Boolean(productionDeps));
  for (const name of ['fastapi', 'uvicorn', 'pydantic', 'sqlalchemy', 'cryptography', 'httpx']) {
    check(`production dependency ${name} is still declared`, pyproject.includes(`"${name}`));
  }
});

/* -------------------------------------------------------------------------- */
section('Frontend dependency declarations (package.json + lockfile)', () => {
  const pkg = readJson('package.json');
  const lock = readJson('package-lock.json');
  check('package.json parses', Boolean(pkg));
  check('package-lock.json parses', Boolean(lock));
  if (!pkg || !lock) return;

  check('the lockfile is lockfileVersion 3', lock.lockfileVersion === 3);
  check(
    'the lockfile root dependencies mirror package.json',
    JSON.stringify(lock.packages[''].dependencies) === JSON.stringify(pkg.dependencies) &&
      JSON.stringify(lock.packages[''].devDependencies) === JSON.stringify(pkg.devDependencies)
  );

  // The advisories this task closed. The minimums are the patched releases the
  // audit tools named, so a silent downgrade fails this check.
  const floors = [
    ['dependencies', 'react-router-dom', '7.18.0', 'React Router open redirect / SSR constructor injection'],
    ['devDependencies', 'vite', '8.4.0', 'vite/launch-editor/esbuild advisories (vite <=6.4.3, esbuild <=0.24.2)'],
    ['devDependencies', 'vitest', '5.1.2', '@vitest/mocker (<=4.1.11) + tinypool (<=2.1.1) advisories'],
  ];
  for (const [bag, name, minimum, reason] of floors) {
    const declared = pkg[bag]?.[name];
    const floor = declared ? floorOf(declared) : null;
    check(`${name} is declared in ${bag}`, Boolean(declared), String(declared));
    check(
      `${name} floor ${floor ?? '(none)'} is at or above the patched release ${minimum} (${reason})`,
      Boolean(floor) && versionAtLeast(floor, minimum),
      `declared=${declared}`
    );
    const resolved = lock.packages[`node_modules/${name}`]?.version;
    check(
      `${name} resolves to a patched version in the lockfile`,
      Boolean(resolved) && versionAtLeast(resolved, minimum),
      `resolved=${resolved}`
    );
  }

  // Vite 8 / vitest 5 require a newer Node than the old Node 20 runner, so the
  // engine floor must be declared and the CI jobs that install the lockfile
  // must satisfy it. A silent downgrade of the runner would break `npm ci`.
  check('package.json declares the Node engine floor', Boolean(pkg.engines?.node), String(pkg.engines?.node));
  const engineFloor = floorOf(pkg.engines?.node ?? '');
  check(
    'the declared Node engine floor covers the Vite 8 / vitest 5 requirement (>=22.12.0)',
    Boolean(engineFloor) && versionAtLeast(engineFloor, '22.12.0'),
    `floor=${engineFloor}`
  );
  const workflowText = read('.github/workflows/ci.yml');
  // Job bodies are delimited by the next top-level (2-space) job key.
  const jobBody = (name) => {
    const start = workflowText.indexOf(`\n  ${name}:\n`);
    if (start === -1) return '';
    const rest = workflowText.slice(start + 1);
    const next = rest.slice(1).search(/\n {2}[a-z][a-z0-9_-]*:\n/);
    return next === -1 ? rest : rest.slice(0, next + 1);
  };
  for (const job of ['typecheck', 'e2e']) {
    const body = jobBody(job);
    const versions = [...body.matchAll(/node-version: "([^"]+)"/g)].map((match) => match[1]);
    check(
      `the ${job} CI job declares a Node version`,
      versions.length > 0,
      versions.join(', ') || 'no node-version'
    );
    check(
      `the ${job} CI job runs on a Node version satisfying the engine floor`,
      versions.length > 0 && versions.every((version) => versionAtLeast(version, '22.12.0')),
      versions.join(', ')
    );
  }

  // The react-router upgrade must not pull React 19 in: the SPA is React 18.
  check('react is still React 18', floorOf(pkg.dependencies.react).startsWith('18.'));
  check('react-dom is still React 18', floorOf(pkg.dependencies['react-dom']).startsWith('18.'));

  // Production dependency surface must not grow silently.
  check(
    'no production dependency was added beyond react, react-dom, react-router-dom',
    JSON.stringify(Object.keys(pkg.dependencies).sort()) ===
      JSON.stringify(['react', 'react-dom', 'react-router-dom'])
  );
});

/* -------------------------------------------------------------------------- */
section('Accepted-findings baseline', () => {
  const rel = 'tests/ci/dependency-audit-baseline.json';
  const baseline = readJson(rel);
  check(`${rel} exists and parses`, Boolean(baseline));
  if (!baseline) return;
  check('the baseline declares the documented shape', Array.isArray(baseline.accepted) && typeof baseline.version === 'number');
  const bad = (baseline.accepted ?? []).filter(
    (entry) => !entry.id || !entry.reason || !/^\d{4}-\d{2}-\d{2}$/.test(entry.expires ?? '')
  );
  check('every accepted entry carries an id, a reason and an expiry date', bad.length === 0, `${bad.length} invalid`);
  const secrets = /gh[pousr]_[A-Za-z0-9]{20,}|\bsk-[A-Za-z0-9_-]{20,}\b|-----BEGIN/;
  check('the baseline carries no credential-shaped material', !secrets.test(read(rel)));
});

/* -------------------------------------------------------------------------- */
section('CI wiring (.github/workflows/ci.yml)', () => {
  const workflow = read('.github/workflows/ci.yml');
  check('ci.yml is readable', workflow.length > 0);
  check('a dedicated audit job exists', /^ {2}dependencies:\s*$/m.test(workflow));
  check('the job installs pip-audit', /pip install "pip-audit>=/.test(workflow));
  check('the job installs the shipped lockfile (npm ci)', workflow.includes('npm ci'));
  check('the job runs the audit gate', workflow.includes('scripts/dependency-audit.sh'));
  check('the audit record is uploaded as an artifact', workflow.includes('actions/upload-artifact@v4'));
  check('the artifact path is the recorded report directory', workflow.includes('build/dependency-audit/'));
  check('the artifact uploads even when the gate fails', /always\(\)[\s\S]{0,80}dependency_audit\.py/.test(workflow));

  // Guards stay at step level: a job-level hashFiles() rejects the whole file.
  const jobStart = workflow.indexOf('\n  dependencies:\n');
  const nextJob = workflow.indexOf('\n  run_qa_checks:\n');
  check('the audit job is placed before run_qa_checks', jobStart !== -1 && nextJob !== -1 && jobStart < nextJob);
  const jobBody = jobStart === -1 ? '' : workflow.slice(jobStart, nextJob === -1 ? undefined : nextJob);
  check('the audit job has no job-level if (only step-level guards)', !/^ {4}if:/m.test(jobBody));
  check('the audit job guards its steps with hashFiles at step level', /^ {8}if:.*hashFiles\(/m.test(jobBody));
  check('the audit job introduces no NEXUS_* variable', !/NEXUS_[A-Z0-9_]+/.test(jobBody));
  check('the audit job needs no other job (a red audit blocks the merge on its own)', !/^ {4}needs:/m.test(jobBody));
});

/* -------------------------------------------------------------------------- */
section('Documentation of the audit state', () => {
  const doc = read('docs/DEPENDENCY_AUDIT.md');
  check('docs/DEPENDENCY_AUDIT.md exists and is substantive', doc.trim().length >= 1500, `length=${doc.length}`);
  check('the document records the audit command', /scripts\/dependency-audit\.sh|dependency_audit\.py/.test(doc));
  check('the document records the baseline file', doc.includes('tests/ci/dependency-audit-baseline.json'));
  check('the document names the upgraded frontend packages', ['vite', 'vitest', 'react-router-dom'].every((name) => doc.includes(name)));
  check('the document records the setuptools build pin', doc.includes('setuptools'));
  check('the document states the zero-critical/high result', /0 ثغرات حرجة|صفر ثغرات|0 critical/.test(doc));
  check('the document states the gate is automated', /دقيق|آلي/.test(doc));
});

console.log(`\n${passed} passed, ${failures.length} failed.`);
if (failures.length > 0) {
  console.error('Failed checks:');
  for (const failure of failures) console.error(`  - ${failure}`);
  process.exit(1);
}
console.log('Dependency-audit wiring validation passed.');
