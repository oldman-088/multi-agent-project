import { expect, type Page } from '@playwright/test';
import axe, { type AxeResults } from 'axe-core';

export const WCAG_AXE_TAGS = [
  'wcag2a',
  'wcag2aa',
  'wcag21a',
  'wcag21aa',
  'wcag22aa',
  'best-practice',
] as const;

export async function runAxe(page: Page): Promise<AxeResults> {
  const alreadyInjected = await page.evaluate(
    () => typeof (window as unknown as { axe?: unknown }).axe !== 'undefined',
  );
  if (!alreadyInjected) {
    await page.addScriptTag({ content: axe.source });
  }

  return page.evaluate(async (tags) => {
    const browserAxe = (window as unknown as { axe: typeof axe }).axe;
    return browserAxe.run(document, {
      runOnly: {
        type: 'tag',
        values: [...tags],
      },
    });
  }, WCAG_AXE_TAGS);
}

export async function expectNoAxeViolations(page: Page, contextLabel: string): Promise<AxeResults> {
  const results = await runAxe(page);
  const blocking = results.violations.filter(
    (violation) => violation.impact === 'critical' || violation.impact === 'serious',
  );

  expect(
    blocking.map((violation) => ({
      id: violation.id,
      impact: violation.impact,
      help: violation.help,
      nodes: violation.nodes.map((node) => ({
        target: node.target,
        summary: node.failureSummary,
      })),
    })),
    `${contextLabel} produced critical or serious axe violations`,
  ).toEqual([]);

  expect(
    results.passes.length + results.violations.length,
    `${contextLabel} axe scan must evaluate rules (non-vacuous)`,
  ).toBeGreaterThan(0);

  return results;
}
