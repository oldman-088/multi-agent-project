#!/usr/bin/env node
/**
 * Automated test for the committed RTL/LTR screenshot baselines.
 *
 * The browser half of the gate lives in `tests/a11y/screenshots.a11y.spec.ts`
 * and needs Chromium. This half needs NOTHING but Node built-ins, so it runs in
 * the always-on `validate` CI job (and locally with plain `node`): a pull request
 * can never merge with a missing, orphaned, mis-named or corrupt RTL/LTR
 * baseline just because the browser job was skipped.
 *
 * Ground truth is `tests/a11y/support/snapshots.ts` — the same module the
 * Playwright suite imports — so the static list and the browser run cannot
 * drift apart. It is parsed here as text (no TypeScript loader, no install).
 *
 * Checks enforced:
 *   - the baseline root exists and holds the three `<locale>-<direction>` dirs;
 *   - the declared baseline set covers every MAIN_PAGES entry in Arabic (RTL)
 *     and English (LTR), and the representative Persian (RTL) pages;
 *   - every declared baseline is committed at
 *     `docs/screenshots/a11y/<locale>-<direction>/<slug>.png`;
 *   - every committed PNG is a real PNG of the fixed capture viewport;
 *   - there are no orphan PNGs (a file nobody declares) and no stray files;
 *   - no baseline directory claims a direction its locale does not have;
 *   - the Playwright config still captures at the declared viewport and the
 *     suite still reads the shared baseline module (anti-drift on the wiring).
 */

import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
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

const SUPPORT_PAGES = 'tests/a11y/support/pages.ts';
const SUPPORT_SNAPSHOTS = 'tests/a11y/support/snapshots.ts';
const SCREENSHOT_SPEC = 'tests/a11y/screenshots.a11y.spec.ts';
const A11Y_CONFIG = 'tests/a11y/playwright.config.ts';

/* -------------------------------------------------------------------------- */
/* Ground truth: pages.ts (slug/name/path) and snapshots.ts (baseline set).    */
/* -------------------------------------------------------------------------- */

/** Parse the `MAIN_PAGES` array literal into `{slug, path}` records. */
function parseMainPages(source) {
  const start = source.indexOf('export const MAIN_PAGES');
  if (start === -1) return [];
  const end = source.indexOf('] as const;', start);
  const body = source.slice(start, end === -1 ? undefined : end);
  const pages = [];
  for (const match of body.matchAll(
    /slug:\s*'([^']+)'[\s\S]*?path:\s*'([^']+)'/g,
  )) {
    pages.push({ slug: match[1], path: match[2] });
  }
  return pages;
}

/** Parse `EXTRA_RTL_SCREENSHOT_SLUGS` (the Persian subset). */
function parseExtraRtlSlugs(source) {
  const match = source.match(/EXTRA_RTL_SCREENSHOT_SLUGS[^=]*=\s*\[([^\]]*)\]/);
  if (!match) return [];
  return [...match[1].matchAll(/'([^']+)'/g)].map((m) => m[1]);
}

/**
 * Parse the literal `baselineFor('<locale>', <destination>)` calls of the
 * `SCREENSHOT_BASELINES` array. This mirrors exactly what the TypeScript module
 * evaluates at runtime — including the per-locale mapping and the `MAIN_PAGES`
 * spread that precedes the explicit Persian entries — so the static gate sees
 * the same 16 baselines the browser suite captures.
 */
function parseBaselineCalls(source) {
  const start = source.indexOf('export const SCREENSHOT_BASELINES');
  if (start === -1) return { mappedLocales: [], explicit: [] };
  const end = source.indexOf('\n];', start);
  const body = source.slice(start, end === -1 ? undefined : end);

  const mappedLocales = [
    ...body.matchAll(/\.\.\.MAIN_PAGES\.map\(\(destination\)\s*=>\s*baselineFor\('([a-z]{2})'/g),
  ].map((m) => m[1]);

  const explicit = [
    ...body.matchAll(
      /baselineFor\('([a-z]{2})',\s*MAIN_PAGES\.find\(\(page\)\s*=>\s*page\.slug\s*===\s*'([^']+)'\)/g,
    ),
  ].map((m) => ({ locale: m[1], slug: m[2] }));

  return { mappedLocales, explicit };
}

const pagesSource = read(SUPPORT_PAGES);
const snapshotsSource = read(SUPPORT_SNAPSHOTS);
const mainPages = parseMainPages(pagesSource);
const extraRtlSlugs = parseExtraRtlSlugs(snapshotsSource);
const baselineCalls = parseBaselineCalls(snapshotsSource);
const screenshotRootRelative =
  snapshotsSource.match(/SCREENSHOT_ROOT_RELATIVE\s*=\s*'([^']+)'/)?.[1] ?? '';
const viewportMatch = snapshotsSource.match(
  /SCREENSHOT_VIEWPORT\s*=\s*\{\s*width:\s*(\d+)\s*,\s*height:\s*(\d+)\s*\}/,
);
const expectedWidth = Number(viewportMatch?.[1]);
const expectedHeight = Number(viewportMatch?.[2]);

const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

function pngSize(bytes) {
  if (bytes.byteLength < 24 || !bytes.subarray(0, 8).equals(PNG_SIGNATURE)) return null;
  if (bytes.subarray(12, 16).toString('ascii') !== 'IHDR') return null;
  return { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20) };
}

const EXPECTED_DIRECTION = { ar: 'rtl', fa: 'rtl', en: 'ltr' };

/**
 * The baseline set the browser suite will capture, derived from the shared
 * module exactly the way it evaluates: `MAIN_PAGES` per mapped locale (so
 * adding a page automatically requires both baselines), plus the explicit
 * Persian entries, whose slugs are read from `EXTRA_RTL_SCREENSHOT_SLUGS`.
 */
const declaredBaselines = [
  ...baselineCalls.mappedLocales.flatMap((locale) =>
    mainPages.map((page) => ({ locale, slug: page.slug })),
  ),
  ...baselineCalls.explicit,
].map(({ locale, slug }) => ({
  locale,
  slug,
  relativePath: `${screenshotRootRelative}/${locale}-${EXPECTED_DIRECTION[locale]}/${slug}.png`,
}));

section('Baseline inventory (shared support module)', () => {
  check('tests/a11y/support/pages.ts declares MAIN_PAGES', mainPages.length >= 7, `${mainPages.length} pages`);
  check(
    'tests/a11y/support/snapshots.ts declares the baseline root',
    screenshotRootRelative === 'docs/screenshots/a11y',
    screenshotRootRelative || '(missing)',
  );
  check(
    'tests/a11y/support/snapshots.ts declares the 1280x800 capture viewport',
    expectedWidth === 1280 && expectedHeight === 800,
    `${expectedWidth}x${expectedHeight}`,
  );
  check(
    'the Persian (RTL) subset is declared and non-empty',
    extraRtlSlugs.length >= 2,
    extraRtlSlugs.join(', ') || '(none)',
  );
  check(
    'every Persian slug names a real main page',
    extraRtlSlugs.every((slug) => mainPages.some((page) => page.slug === slug)),
    extraRtlSlugs.filter((slug) => !mainPages.some((page) => page.slug === slug)).join(', '),
  );
  check(
    'the explicit Persian baselines are exactly the declared Persian subset',
    JSON.stringify(baselineCalls.explicit.map((b) => b.slug).sort()) ===
      JSON.stringify([...extraRtlSlugs].sort()),
    `baselines: ${baselineCalls.explicit.map((b) => b.slug).join(', ')}`,
  );
  check(
    'the baseline set maps at least Arabic (RTL) and English (LTR) over MAIN_PAGES',
    baselineCalls.mappedLocales.includes('ar') && baselineCalls.mappedLocales.includes('en'),
    baselineCalls.mappedLocales.join(', '),
  );
  check(
    'the derived baseline set is non-empty and unique',
    declaredBaselines.length > 0 &&
      new Set(declaredBaselines.map((b) => b.relativePath)).size === declaredBaselines.length,
    `${declaredBaselines.length} baselines`,
  );
});

section('Coverage: RTL and LTR for every main page', () => {
  // Measured against the files that are actually committed, not against the
  // declaration: a page present in MAIN_PAGES whose baseline file is absent is a
  // real gap, and naming the page is what makes the failure actionable.
  for (const locale of ['ar', 'en']) {
    const committed = new Set(
      declaredBaselines
        .filter((b) => b.locale === locale && existsSync(join(root, ...b.relativePath.split('/'))))
        .map((b) => b.slug),
    );
    const missing = mainPages.map((page) => page.slug).filter((slug) => !committed.has(slug));
    check(
      `every MAIN_PAGES entry has a committed ${locale}-${EXPECTED_DIRECTION[locale]} baseline`,
      missing.length === 0,
      `missing: ${missing.join(', ')}`,
    );
  }
  check(
    'both layout directions are represented (RTL and LTR)',
    new Set(declaredBaselines.map((b) => EXPECTED_DIRECTION[b.locale])).size === 2,
  );
});

section('Committed baselines on disk', () => {
  const screenshotRoot = join(root, ...screenshotRootRelative.split('/'));
  check('the baseline root exists', existsSync(screenshotRoot), screenshotRootRelative);
  if (!existsSync(screenshotRoot)) return;

  for (const dir of ['ar-rtl', 'en-ltr', 'fa-rtl']) {
    check(`baseline directory ${dir}/ exists`, existsSync(join(screenshotRoot, dir)), dir);
  }

  const missing = [];
  const wrongSize = [];
  for (const baseline of declaredBaselines) {
    const absolute = join(root, ...baseline.relativePath.split('/'));
    if (!existsSync(absolute)) {
      missing.push(baseline.relativePath);
      continue;
    }
    const size = pngSize(readFileSync(absolute));
    if (size === null) {
      wrongSize.push(`${baseline.relativePath} (not a PNG)`);
    } else if (size.width !== expectedWidth || size.height !== expectedHeight) {
      wrongSize.push(
        `${baseline.relativePath} (${size.width}x${size.height}, expected ${expectedWidth}x${expectedHeight})`,
      );
    }
  }
  check(
    `${declaredBaselines.length} declared baselines are all committed`,
    missing.length === 0,
    `missing: ${missing.join(', ')}`,
  );
  check(
    'every committed baseline is a PNG of the capture viewport',
    wrongSize.length === 0,
    wrongSize.join(', '),
  );
});

section('No orphan or mis-placed screenshot files', () => {
  const screenshotRoot = join(root, ...screenshotRootRelative.split('/'));
  if (!existsSync(screenshotRoot)) return;

  const declared = new Set(declaredBaselines.map((b) => b.relativePath));
  const onDisk = [];
  for (const entry of readdirSync(screenshotRoot)) {
    const dirPath = join(screenshotRoot, entry);
    if (!statSync(dirPath).isDirectory()) {
      onDisk.push(`${screenshotRootRelative}/${entry}`);
      continue;
    }
    for (const file of readdirSync(dirPath)) {
      onDisk.push(`${screenshotRootRelative}/${entry}/${file}`);
    }
  }
  const orphans = onDisk.filter((path) => !declared.has(path));
  check(
    'no committed screenshot is untracked by the baseline set (orphan)',
    orphans.length === 0,
    `orphans: ${orphans.join(', ')}`,
  );

  const misPlaced = declaredBaselines.filter((baseline) => {
    const dir = EXPECTED_DIRECTION[baseline.locale];
    return !baseline.relativePath.includes(`/${baseline.locale}-${dir}/`);
  });
  check(
    'every baseline sits under its locale-direction directory',
    misPlaced.length === 0,
    misPlaced.map((b) => b.relativePath).join(', '),
  );
});

section('Wiring: the browser suite still uses the shared baseline set', () => {
  const spec = read(SCREENSHOT_SPEC);
  check('tests/a11y/screenshots.a11y.spec.ts exists', spec.trim().length > 0);
  check(
    'the screenshot suite imports SCREENSHOT_BASELINES from the support module',
    /from\s+'\.\/support\/snapshots'/.test(spec) && spec.includes('SCREENSHOT_BASELINES'),
  );
  check(
    'the screenshot suite still honours the explicit UPDATE_SCREENSHOTS refresh',
    spec.includes("process.env.UPDATE_SCREENSHOTS === '1'"),
  );
  check(
    'the screenshot suite asserts the committed file exists',
    spec.includes('Committed screenshot must exist at'),
  );

  const config = read(A11Y_CONFIG);
  check(
    'the a11y Playwright config captures at the declared viewport',
    new RegExp(`viewport:\\s*\\{\\s*width:\\s*${expectedWidth}\\s*,\\s*height:\\s*${expectedHeight}\\s*\\}`).test(
      config,
    ),
  );

  const pkg = read('package.json');
  check('package.json exposes the a11y suite (test:a11y)', pkg.includes('"test:a11y"'));
  check(
    'package.json exposes the explicit baseline refresh (screenshots)',
    pkg.includes('"screenshots"'),
  );
});

section('CI wiring (the gate must be scheduled, not just present)', () => {
  const workflow = read('.github/workflows/ci.yml');
  check('the CI workflow runs the a11y suite', workflow.includes('npm run test:a11y'));
  check(
    'the CI workflow runs this snapshot inventory check',
    workflow.includes('node tests/ci/check-a11y-snapshots.mjs'),
  );
  check(
    'a screenshot baseline diff blocks the merge (the a11y job is a CI job)',
    /^ {2}a11y:\s*$/m.test(workflow),
  );
});

console.log(`\n${passed} passed, ${failures.length} failed.`);
if (failures.length > 0) {
  console.error('Failed checks:');
  for (const failure of failures) console.error(`  - ${failure}`);
  process.exit(1);
}
console.log('RTL/LTR screenshot baseline validation passed.');
