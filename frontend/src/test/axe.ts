import type { AxeResults, Result, RunOptions } from 'axe-core';

/**
 * Shared plumbing for the axe/WCAG accessibility suite (SPEC §8.2).
 *
 * It is intentionally a `.ts` (not `.tsx`) helper so that the only executable
 * component tests live in `*.test.tsx` files.
 */

export type Locale = 'ar' | 'en' | 'fa';

export const LOCALES: Locale[] = ['ar', 'en', 'fa'];

/** WCAG 2.0/2.1/2.2 A + AA rule sets — the level SPEC §8.2 commits to. */
export const WCAG_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

/**
 * Impacts that fail the suite. SPEC §8.2 requires WCAG AA, so `serious` and
 * `critical` findings block a journey; `moderate` / `minor` are reported in the
 * failure message for visibility but do not fail the run.
 */
export const BLOCKING_IMPACTS = ['critical', 'serious'] as const;

/**
 * jsdom cannot compute layout or paint, so `color-contrast` can never be decided
 * there (axe always reports it as "incomplete"). Contrast is enforced by
 * (a) a deterministic token-contrast test over `frontend/src/styles.css` in
 * `accessibility.test.tsx`, and (b) `axe` inside the Playwright E2E suite, which
 * runs in a real browser (SPEC §9). Every other rule stays enabled here.
 */
export const AXE_OPTIONS: RunOptions = {
  runOnly: { type: 'tag', values: WCAG_TAGS },
  rules: { 'color-contrast': { enabled: false } },
  resultTypes: ['violations'],
};

export function blockingViolations(violations: Result[]): Result[] {
  return violations.filter(
    (v) => v.impact === 'critical' || v.impact === 'serious',
  );
}

export function nonBlockingViolations(violations: Result[]): Result[] {
  return violations.filter(
    (v) => v.impact !== 'critical' && v.impact !== 'serious',
  );
}

/** Human-readable one-line-per-node description used in assertion messages. */
export function describeViolations(violations: Result[]): string {
  if (violations.length === 0) return '(none)';
  return violations
    .map((v) => {
      const nodes = v.nodes
        .map((n) => `      - ${n.target.join(' ')} :: ${(n.failureSummary ?? '').replace(/\n/g, ' | ')}`)
        .join('\n');
      return `  [${v.impact ?? 'n/a'}] ${v.id}: ${v.help}\n${nodes}`;
    })
    .join('\n');
}

export interface AxeRun {
  locale: Locale;
  /** Human-readable journey/state name used in assertion messages. */
  journey: string;
  results: AxeResults;
}

/**
 * Asserts the agreed accessibility gate over one or more journeys:
 * no `critical` or `serious` axe violations, and the run actually had something
 * to measure (guards against a silently empty document).
 */
export function expectNoSeriousViolations(runs: AxeRun[]): void {
  const failures: string[] = [];

  for (const { locale, journey, results } of runs) {
    const blocking = blockingViolations(results.violations);
    const advisory = nonBlockingViolations(results.violations);

    if (results.passes.length + results.violations.length === 0) {
      failures.push(`[${locale}] ${journey}: axe returned no rules at all (broken run)`);
      continue;
    }
    if (blocking.length > 0) {
      failures.push(
        `[${locale}] ${journey}: ${blocking.length} blocking (serious/critical) violation(s)\n` +
          describeViolations(blocking) +
          (advisory.length > 0 ? `\n    non-blocking (moderate/minor):\n${describeViolations(advisory)}` : ''),
      );
    }
  }

  if (failures.length > 0) {
    throw new Error(`Accessibility gate failed:\n\n${failures.join('\n\n')}\n`);
  }
}
