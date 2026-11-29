import { expect, test, type Page } from '@playwright/test';
import axe from 'axe-core';

const LOCALES = ['ar', 'en', 'fa'] as const;
const PAGES = [
  { name: 'command center', path: '/command-center' },
  { name: 'login', path: '/login' },
  { name: 'chat', path: '/chat' },
  { name: 'agents', path: '/agents' },
  { name: 'connections', path: '/connections' },
  { name: 'runs', path: '/runs' },
  { name: 'approvals', path: '/approvals' },
] as const;

async function applyLocale(page: Page, locale: string) {
  await page.addInitScript((language) => {
    localStorage.setItem('i18nextLng', language);
  }, locale);
}

async function installAxe(page: Page) {
  await page.addScriptTag({ content: axe.source });
}

test.describe('real-browser axe accessibility journeys', () => {
  for (const locale of LOCALES) {
    for (const destination of PAGES) {
      test(`${destination.name} (${locale}) has no critical or serious WCAG violations`, async ({ page }) => {
        await applyLocale(page, locale);
        await page.goto(destination.path);

        await expect(page.getByTestId('app-shell')).toBeVisible();
        const readiness = {
          '/command-center': 'command-center-heading',
          '/login': 'login-heading',
          '/chat': 'chat-heading',
          '/agents': 'agents-heading',
          '/connections': 'connections-heading',
          '/runs': 'runs-heading',
          '/approvals': 'approvals-heading',
        }[destination.path];
        await expect(page.getByTestId(readiness!)).toBeVisible();
        await expect(page.locator('html')).toHaveAttribute('lang', locale);
        await expect(page.locator('html')).toHaveAttribute('dir', locale === 'en' ? 'ltr' : 'rtl');

        await installAxe(page);
        const result = await page.evaluate(async () => {
          // axe is injected above so it executes against Chromium's computed styles,
          // including color contrast which cannot be measured by jsdom.
          return await (window as Window & { axe: typeof axe }).axe.run(document, {
            runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'] },
            resultTypes: ['violations'],
          });
        });
        const blocking = result.violations.filter((violation) =>
          violation.impact === 'critical' || violation.impact === 'serious',
        );
        expect(
          blocking.map((violation) => ({
            id: violation.id,
            impact: violation.impact,
            help: violation.help,
            nodes: violation.nodes.map((node) => ({ target: node.target, summary: node.failureSummary })),
          })),
          `${destination.name} (${locale}) axe violations`,
        ).toEqual([]);
        expect(result.passes.length + result.violations.length).toBeGreaterThan(0);
      });
    }
  }
});
