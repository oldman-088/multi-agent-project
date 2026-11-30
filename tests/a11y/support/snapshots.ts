import {
  MAIN_PAGES,
  expectedDirectionForLocale,
  type A11yLocale,
  type ExpectedDir,
  type MainPageDefinition,
} from './pages';

/**
 * Single source of truth for the committed RTL/LTR screenshot baselines.
 *
 * Both consumers read this module, so the browser suite and the dependency-free
 * CI checker (`tests/ci/check-a11y-snapshots.mjs`) can never disagree about
 * which baselines must exist:
 *   - `tests/a11y/screenshots.a11y.spec.ts` captures and verifies them;
 *   - `tests/ci/check-a11y-snapshots.mjs` proves the committed set is exactly
 *     this list (no missing baseline, no orphan file) without needing a browser.
 *
 * Layout contract: `docs/screenshots/a11y/<locale>-<direction>/<slug>.png`,
 * captured at the fixed viewport below so a committed file is comparable across
 * runs. The stable directory names are what make the baseline set auditable by
 * static checks and by reviewers.
 */

/** Repository-relative root of the committed RTL/LTR baselines. */
export const SCREENSHOT_ROOT_RELATIVE = 'docs/screenshots/a11y';

/**
 * The fixed capture viewport. It is repeated in
 * `tests/a11y/playwright.config.ts` (`use.viewport`) and asserted by the CI
 * checker, because a baseline is only meaningful at the size it was captured.
 */
export const SCREENSHOT_VIEWPORT = { width: 1280, height: 800 } as const;

/**
 * Persian (RTL) is a first-class locale but is not mirrored for every page: it
 * shares the RTL layout code path with Arabic, so it is covered on a
 * representative subset (the shell plus a dense, form-heavy screen) instead of
 * doubling the whole Arabic set. These are the two slugs the `fa` baselines in
 * `SCREENSHOT_BASELINES` below refer to; the static checker cross-checks the two.
 */
export const EXTRA_RTL_SCREENSHOT_SLUGS: readonly string[] = ['command-center', 'connections'];

export interface ScreenshotBaseline {
  locale: A11yLocale;
  direction: ExpectedDir;
  destination: MainPageDefinition;
  /** Repository-relative POSIX path of the committed baseline PNG. */
  relativePath: string;
}

/** `docs/screenshots/a11y/ar-rtl/chat.png` — never OS-separator dependent. */
export function baselineRelativePath(locale: A11yLocale, slug: string): string {
  return `${SCREENSHOT_ROOT_RELATIVE}/${locale}-${expectedDirectionForLocale(locale)}/${slug}.png`;
}

function baselineFor(locale: A11yLocale, destination: MainPageDefinition): ScreenshotBaseline {
  return {
    locale,
    direction: expectedDirectionForLocale(locale),
    destination,
    relativePath: baselineRelativePath(locale, destination.slug),
  };
}

/**
 * The complete baseline set: every main page in Arabic (RTL) and English (LTR),
 * plus the representative Persian (RTL) pages above.
 *
 * Built from the literal calls to `baselineFor(...)` below. Both consumers parse
 * the literal `baselineFor('<locale>', <destination>)` calls out of this file —
 * the type-safe spec at runtime (the calls really run) and the dependency-free
 * `tests/ci/check-a11y-snapshots.mjs` as text (no TypeScript loader, no
 * install) — so the baseline set has exactly one definition and the two can
 * never disagree about which files must be committed. Add a page to
 * `MAIN_PAGES` and it automatically needs both an Arabic and an English
 * baseline; add a Persian page only through the two extra entries below.
 */
export const SCREENSHOT_BASELINES: readonly ScreenshotBaseline[] = [
  ...MAIN_PAGES.map((destination) => baselineFor('ar', destination)),
  ...MAIN_PAGES.map((destination) => baselineFor('en', destination)),
  baselineFor('fa', MAIN_PAGES.find((page) => page.slug === 'command-center')!),
  baselineFor('fa', MAIN_PAGES.find((page) => page.slug === 'connections')!),
];
