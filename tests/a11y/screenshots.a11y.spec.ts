import { existsSync, mkdirSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';
import { openMainPage } from './support/pages';
import {
  SCREENSHOT_BASELINES,
  SCREENSHOT_ROOT_RELATIVE,
  SCREENSHOT_VIEWPORT,
} from './support/snapshots';

/**
 * RTL (Arabic/Persian) and LTR (English) screenshot gate.
 *
 * For every baseline declared in `tests/a11y/support/snapshots.ts` the suite
 * checks three independent things in a real Chromium render:
 *
 *  1. **The page lays out without horizontal overflow.** An RTL page that
 *     overflows the viewport is the classic mirrored-layout regression (a
 *     physical `left`/`right` rule creeping back in), so it fails here rather
 *     than showing up in a screenshot a human has to notice.
 *  2. **A fresh capture is produced** at the fixed capture viewport. The PNG
 *     goes to the Playwright output directory on every run (published as a CI
 *     artifact) and replaces the tracked baseline only when
 *     `UPDATE_SCREENSHOTS=1` is set explicitly.
 *  3. **The committed baseline is intact**: it exists at the declared path and
 *     is a valid PNG of the capture viewport.
 *
 * Deliberate scope note: the comparison against the committed baseline is
 * structural (presence + dimensions), not a pixel diff. Font rasterisation
 * differs between the CI image, a developer laptop and a local container, so a
 * pixel diff would either be flaky or force everyone onto one OS. Layout drift
 * is caught by the browser assertions here (overflow + the header mirroring in
 * `support/pages.ts`) and by the axe run in `pages.a11y.spec.ts`; the PNG
 * artifact a human reviews alongside the run is what shows a visual change.
 */

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '..', '..');
const screenshotsRoot = join(repoRoot, ...SCREENSHOT_ROOT_RELATIVE.split('/'));
const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

function absoluteBaselinePath(relativePath: string): string {
  return join(repoRoot, ...relativePath.split('/'));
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

test.describe('tests/a11y: RTL (Arabic/Persian) and LTR (English) frontend screenshots', () => {
  test('every declared baseline is committed at its expected path', async () => {
    expect(existsSync(screenshotsRoot), `missing baseline root ${screenshotsRoot}`).toBe(true);
    const missing = SCREENSHOT_BASELINES.filter(
      (baseline) => !existsSync(absoluteBaselinePath(baseline.relativePath)),
    ).map((baseline) => baseline.relativePath);
    expect(missing, `committed RTL/LTR baselines are missing: ${missing.join(', ')}`).toEqual([]);
  });

  for (const { locale, direction, destination, relativePath } of SCREENSHOT_BASELINES) {
    const slug = destination.slug;

    test(`captures and verifies ${locale}-${direction}/${slug}.png`, async (
      { page },
      testInfo,
    ) => {
      // A baseline only means something at the size it was captured, so a
      // future config change that moves the viewport fails loudly here.
      expect(page.viewportSize(), 'capture viewport must match SCREENSHOT_VIEWPORT').toEqual({
        width: SCREENSHOT_VIEWPORT.width,
        height: SCREENSHOT_VIEWPORT.height,
      });

      await openMainPage(page, destination, locale);

      // 1. No horizontal overflow in the active direction.
      const overflow = await page.evaluate(() => {
        const root = document.documentElement;
        return {
          scrollWidth: root.scrollWidth,
          clientWidth: root.clientWidth,
          dir: root.getAttribute('dir'),
        };
      });
      expect(overflow.dir, `${slug} [${locale}] must declare its direction`).toBe(direction);
      expect(
        overflow.scrollWidth,
        `${slug} [${locale}] overflows the ${SCREENSHOT_VIEWPORT.width}px viewport ` +
          `horizontally (scrollWidth ${overflow.scrollWidth} > clientWidth ${overflow.clientWidth})`,
      ).toBeLessThanOrEqual(overflow.clientWidth + 1);

      // 2. Fresh capture: written to the Playwright output directory (published
      // as a CI artifact) unless an explicit baseline refresh was requested.
      const trackedFile = absoluteBaselinePath(relativePath);
      const updateTracked = process.env.UPDATE_SCREENSHOTS === '1';
      const outputTarget = updateTracked
        ? trackedFile
        : testInfo.outputPath(`${locale}-${direction}-${slug}.png`);

      mkdirSync(dirname(outputTarget), { recursive: true });
      const livePng = await page.screenshot({
        path: outputTarget,
        fullPage: false,
        animations: 'disabled',
      });
      assertValidPngDimensions(
        livePng,
        SCREENSHOT_VIEWPORT.width,
        SCREENSHOT_VIEWPORT.height,
        `live ${relativePath}`,
      );
      await testInfo.attach(`${locale}-${direction}-${slug}.png`, {
        body: livePng,
        contentType: 'image/png',
      });

      // 3. The committed baseline is intact.
      expect(existsSync(trackedFile), `Committed screenshot must exist at ${relativePath}`).toBe(
        true,
      );
      const trackedBytes = readFileSync(trackedFile);
      assertValidPngDimensions(
        trackedBytes,
        SCREENSHOT_VIEWPORT.width,
        SCREENSHOT_VIEWPORT.height,
        `committed ${relativePath}`,
      );
      if (updateTracked) {
        expect(
          livePng.equals(trackedBytes),
          `baseline ${relativePath} must equal the capture it was just refreshed from`,
        ).toBe(true);
      }
    });
  }
});
