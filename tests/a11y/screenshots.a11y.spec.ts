import { existsSync, mkdirSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';
import {
  MAIN_PAGES,
  expectedDirectionForLocale,
  openMainPage,
  type A11yLocale,
  type MainPageDefinition,
} from './support/pages';

const here = dirname(fileURLToPath(import.meta.url));
const screenshotsRoot = resolve(here, '..', '..', 'docs', 'screenshots', 'a11y');
const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

function committedScreenshotPath(locale: A11yLocale, slug: string): string {
  const dir = expectedDirectionForLocale(locale);
  return join(screenshotsRoot, `${locale}-${dir}`, `${slug}.png`);
}

function assertValidPngDimensions(
  pngBytes: Buffer,
  expectedWidth: number,
  expectedHeight: number,
  label: string,
): void {
  expect(pngBytes.byteLength, `${label} must be a non-trivial PNG`).toBeGreaterThan(2048);
  expect(
    pngBytes.subarray(0, 8).equals(PNG_SIGNATURE),
    `${label} must start with the standard PNG signature`,
  ).toBe(true);
  expect(
    pngBytes.subarray(12, 16).toString('ascii'),
    `${label} first chunk must be IHDR`,
  ).toBe('IHDR');
  const width = pngBytes.readUInt32BE(16);
  const height = pngBytes.readUInt32BE(20);
  expect({ width, height }, `${label} dimensions`).toEqual({
    width: expectedWidth,
    height: expectedHeight,
  });
}

interface ScreenshotTarget {
  locale: A11yLocale;
  destination: MainPageDefinition;
}

const SCREENSHOT_TARGETS: ScreenshotTarget[] = [
  ...MAIN_PAGES.map((destination) => ({ locale: 'ar' as const, destination })),
  ...MAIN_PAGES.map((destination) => ({ locale: 'en' as const, destination })),
  {
    locale: 'fa',
    destination: MAIN_PAGES.find((p) => p.slug === 'command-center')!,
  },
  {
    locale: 'fa',
    destination: MAIN_PAGES.find((p) => p.slug === 'connections')!,
  },
];

test.describe('tests/a11y: RTL (Arabic/Persian) and LTR (English) frontend screenshots', () => {
  for (const { locale, destination } of SCREENSHOT_TARGETS) {
    const dir = expectedDirectionForLocale(locale);
    test(`captures and verifies ${locale}-${dir}/${destination.slug}.png`, async (
      { page },
      testInfo,
    ) => {
      await openMainPage(page, destination, locale);

      const trackedFile = committedScreenshotPath(locale, destination.slug);
      const updateTracked = process.env.UPDATE_SCREENSHOTS === '1';
      const outputTarget = updateTracked
        ? trackedFile
        : testInfo.outputPath(`${locale}-${dir}-${destination.slug}.png`);

      mkdirSync(dirname(outputTarget), { recursive: true });
      const livePng = await page.screenshot({
        path: outputTarget,
        fullPage: false,
        animations: 'disabled',
      });
      assertValidPngDimensions(
        livePng,
        1280,
        800,
        `live ${locale}-${dir}/${destination.slug}.png`,
      );

      expect(
        existsSync(trackedFile),
        `Committed screenshot must exist at ${trackedFile}`,
      ).toBe(true);
      const trackedBytes = readFileSync(trackedFile);
      assertValidPngDimensions(
        trackedBytes,
        1280,
        800,
        `committed ${locale}-${dir}/${destination.slug}.png`,
      );
    });
  }
});
