import { execFileSync } from 'node:child_process';
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, describe, expect, it } from 'vitest';

/**
 * Behavioural test for the dependency-free RTL/LTR baseline gate
 * (`tests/ci/check-a11y-snapshots.mjs`).
 *
 * The gate is what stops a pull request from merging with a missing, orphaned or
 * corrupt Arabic/English/Persian screenshot baseline when the browser job is
 * skipped. Asserting only that the script "exists" would be vacuous, so this
 * test runs it for real:
 *
 *   - against the repository as committed, where it must pass;
 *   - against a throwaway copy of the tree with one baseline deleted, where it
 *     must FAIL and name the missing file (the drift scenario);
 *   - against the same copy with an extra undeclared PNG dropped in, where it
 *     must FAIL as an orphan (the "page added, baseline set not updated" case);
 *   - against a copy whose baseline was replaced with a non-PNG, where it must
 *     FAIL on the image, not silently accept the file's existence.
 *
 * Copies are made with `fs.cpSync` into the OS temp directory, so the working
 * tree is never mutated.
 */

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(here, '..', '..', '..');
const CHECKER_RELATIVE = join('tests', 'ci', 'check-a11y-snapshots.mjs');
const BASELINE_ROOT = join('docs', 'screenshots', 'a11y');

const temporaryRoots: string[] = [];

/** Build a minimal root the checker can run in, mirroring the real layout. */
function makeTree(): string {
  const root = mkdtempSync(join(tmpdir(), 'a11y-snapshot-gate-'));
  temporaryRoots.push(root);
  for (const relative of [
    CHECKER_RELATIVE,
    join('tests', 'a11y', 'support'),
    join('tests', 'a11y', 'screenshots.a11y.spec.ts'),
    join('tests', 'a11y', 'playwright.config.ts'),
    BASELINE_ROOT,
    'package.json',
    join('.github', 'workflows', 'ci.yml'),
  ]) {
    cpSync(join(repoRoot, relative), join(root, relative), { recursive: true });
  }
  return root;
}

interface RunResult {
  status: number;
  output: string;
}

function runChecker(root: string): RunResult {
  try {
    const stdout = execFileSync(process.execPath, [join(root, CHECKER_RELATIVE)], {
      cwd: root,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    return { status: 0, output: stdout };
  } catch (error) {
    const err = error as { status?: number; stdout?: string; stderr?: string };
    return { status: err.status ?? 1, output: `${err.stdout ?? ''}${err.stderr ?? ''}` };
  }
}

afterEach(() => {
  for (const root of temporaryRoots.splice(0)) {
    rmSync(root, { recursive: true, force: true });
  }
});

describe('RTL/LTR screenshot baseline gate (tests/ci/check-a11y-snapshots.mjs)', () => {
  it('passes on the committed tree and reports the inventory it checked', () => {
    const result = runChecker(repoRoot);
    expect(result.status, result.output).toBe(0);
    expect(result.output).toContain('RTL/LTR screenshot baseline validation passed.');
    expect(result.output).toMatch(/declared baselines are all committed/);
    expect(result.output).toContain('both layout directions are represented (RTL and LTR)');
  });

  it('fails when a declared baseline is missing from the tree', () => {
    const root = makeTree();
    rmSync(join(root, BASELINE_ROOT, 'ar-rtl', 'chat.png'));
    const result = runChecker(root);
    expect(result.status).not.toBe(0);
    expect(result.output).toContain('ar-rtl/chat.png');
    expect(result.output).toMatch(/❌ .*declared baselines are all committed/);
  });

  it('fails when an undeclared PNG (an orphan) is committed', () => {
    const root = makeTree();
    const orphan = join(root, BASELINE_ROOT, 'ar-rtl', 'not-a-page.png');
    cpSync(join(root, BASELINE_ROOT, 'ar-rtl', 'chat.png'), orphan);
    const result = runChecker(root);
    expect(result.status).not.toBe(0);
    expect(result.output).toMatch(/❌ .*orphan/);
    expect(result.output).toContain('ar-rtl/not-a-page.png');
  });

  it('fails when a baseline is not a valid PNG or has the wrong dimensions', () => {
    const root = makeTree();
    writeFileSync(join(root, BASELINE_ROOT, 'en-ltr', 'runs.png'), 'not a png');
    const result = runChecker(root);
    expect(result.status).not.toBe(0);
    expect(result.output).toMatch(/❌ .*PNG of the capture viewport/);
    expect(result.output).toContain('en-ltr/runs.png');
  });

  it('fails when a new main page is added without its Arabic/English baselines', () => {
    const root = makeTree();
    // The real drift scenario: a screen is added to MAIN_PAGES but nobody
    // captures the RTL/LTR baselines for it.
    const pagesPath = join(root, 'tests', 'a11y', 'support', 'pages.ts');
    const source = readFileSync(pagesPath, 'utf8');
    // Anchor on the end of the MAIN_PAGES literal (`] as const;` is also used by
    // A11Y_LOCALES, so the FIRST_RUN_PAGE boundary is the unambiguous one).
    const closing = source.indexOf('] as const;\n\nexport const FIRST_RUN_PAGE');
    expect(closing, 'MAIN_PAGES literal boundary must be found').toBeGreaterThan(0);
    writeFileSync(
      pagesPath,
      `${source.slice(0, closing)}  {\n    slug: 'audit-log',\n    name: 'Audit Log',\n    path: '/audit-log',\n    readyTestId: 'audit-log-heading',\n  },\n${source.slice(closing)}`,
    );
    const result = runChecker(root);
    expect(result.status).not.toBe(0);
    expect(result.output).toMatch(/audit-log/);
    expect(result.output).toMatch(/❌ .*every MAIN_PAGES entry has a committed ar-rtl baseline/);
    expect(result.output).toMatch(/❌ .*every MAIN_PAGES entry has a committed en-ltr baseline/);
  });
});
