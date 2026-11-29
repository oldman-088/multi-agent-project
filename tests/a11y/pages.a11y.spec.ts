import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';
import { expectNoAxeViolations } from './support/axe';
import {
  A11Y_LOCALES,
  APP_ROUTE_ALIASES,
  FIRST_RUN_PAGE,
  MAIN_PAGES,
  expectHtmlLanguageAndDirection,
  expectMirroredHeaderLayout,
  openMainPage,
} from './support/pages';

const here = dirname(fileURLToPath(import.meta.url));
const appSourcePath = resolve(here, '..', '..', 'frontend', 'src', 'App.tsx');

test.describe('tests/a11y: route-inventory guard and axe WCAG compliance', () => {
  test('MAIN_PAGES covers every <Route path="..."> declared in frontend/src/App.tsx', () => {
    const appSource = readFileSync(appSourcePath, 'utf8');
    const declaredRoutes = [
      ...appSource.matchAll(/<Route\s+path="([^"]+)"/g),
    ].map((match) => match[1]);

    expect(declaredRoutes.length).toBeGreaterThanOrEqual(7);

    const coveredPaths = new Set<string>([
      ...MAIN_PAGES.map((pageDef) => pageDef.path),
      ...APP_ROUTE_ALIASES,
    ]);
    const uncovered = declaredRoutes.filter((routePath) => !coveredPaths.has(routePath));
    expect(
      uncovered,
      `Every route in frontend/src/App.tsx must be included in MAIN_PAGES (missing: ${uncovered.join(', ')})`,
    ).toEqual([]);
  });

  for (const locale of A11Y_LOCALES) {
    for (const destination of MAIN_PAGES) {
      test(`${destination.name} (${locale}) passes axe WCAG A/AA and sets html lang/dir`, async ({
        page,
      }) => {
        await openMainPage(page, destination, locale);
        await expectNoAxeViolations(page, `${destination.slug} [${locale}]`);
      });
    }

    test(`First-Run Setup (${locale}) passes axe WCAG A/AA and sets html lang/dir`, async ({
      page,
    }) => {
      await openMainPage(page, FIRST_RUN_PAGE, locale, { initialized: false });
      await expectNoAxeViolations(page, `first-run [${locale}]`);
    });
  }

  for (const locale of ['ar', 'en'] as const) {
    test(`Light theme (${locale}) passes axe WCAG A/AA including computed contrast`, async ({
      page,
    }) => {
      await openMainPage(page, MAIN_PAGES[0], locale, { theme: 'light' });
      await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
      await expectNoAxeViolations(page, `command-center light [${locale}]`);
    });

    test(`Command Palette dialog (${locale}) passes axe WCAG A/AA`, async ({ page }) => {
      await openMainPage(page, MAIN_PAGES[0], locale);
      await page.getByTestId('command-palette-trigger').click();
      await expect(page.getByRole('dialog')).toBeVisible();
      await expectNoAxeViolations(page, `command-palette [${locale}]`);
    });

    test(`Emergency-stop banner (${locale}) passes axe WCAG A/AA`, async ({ page }) => {
      await openMainPage(page, MAIN_PAGES[0], locale, { emergencyEngaged: true });
      await expect(page.getByTestId('emergency-stop-banner')).toBeVisible();
      await expectNoAxeViolations(page, `emergency-stop-banner [${locale}]`);
    });

    test(`Runs timeline and Live Browser panel (${locale}) pass axe WCAG A/AA`, async ({
      page,
    }) => {
      const runsDestination = MAIN_PAGES.find((item) => item.slug === 'runs')!;
      await openMainPage(page, runsDestination, locale);
      await page.getByTestId('open-timeline-button').first().click();
      await page.getByTestId('open-live-browser-button').first().click();
      await expect(page.getByTestId('live-browser-panel')).toBeVisible();
      await expectNoAxeViolations(page, `runs-expanded [${locale}]`);
    });
  }

  test('live language switcher updates <html lang>, <html dir>, and RTL/LTR layout across ar -> en -> fa', async ({
    page,
  }) => {
    await openMainPage(page, MAIN_PAGES[0], 'ar');

    await page.getByTestId('language-switch').click();
    await page.getByTestId('lang-en').click();
    await expectHtmlLanguageAndDirection(page, 'en');
    await expectMirroredHeaderLayout(page, 'en');
    await expectNoAxeViolations(page, 'live-switch [en]');

    await page.getByTestId('language-switch').click();
    await page.getByTestId('lang-fa').click();
    await expectHtmlLanguageAndDirection(page, 'fa');
    await expectMirroredHeaderLayout(page, 'fa');
    await expectNoAxeViolations(page, 'live-switch [fa]');

    await page.getByTestId('language-switch').click();
    await page.getByTestId('lang-ar').click();
    await expectHtmlLanguageAndDirection(page, 'ar');
    await expectMirroredHeaderLayout(page, 'ar');
    await expectNoAxeViolations(page, 'live-switch [ar]');
  });
});
