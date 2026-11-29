import { expect, test } from '@playwright/test';
import { runAxe } from './support/axe';

test.describe('tests/a11y: negative-control harness verification', () => {
  test('reports an image without alt text (image-alt)', async ({ page }) => {
    await page.setContent(`
      <!doctype html>
      <html lang="en" dir="ltr">
        <head><title>Missing alt test</title></head>
        <body><main><h1>Gallery</h1><img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" /></main></body>
      </html>
    `);
    const results = await runAxe(page);
    expect(results.violations.map((v) => v.id)).toContain('image-alt');
  });

  test('reports an unnamed interactive button (button-name)', async ({ page }) => {
    await page.setContent(`
      <!doctype html>
      <html lang="en" dir="ltr">
        <head><title>Unnamed button test</title></head>
        <body><main><h1>Toolbar</h1><button type="button"></button></main></body>
      </html>
    `);
    const results = await runAxe(page);
    expect(results.violations.map((v) => v.id)).toContain('button-name');
  });

  test('reports insufficient color contrast in Chromium (color-contrast)', async ({ page }) => {
    await page.setContent(`
      <!doctype html>
      <html lang="en" dir="ltr">
        <head><title>Low contrast test</title></head>
        <body style="background:#808080;color:#767676">
          <main><h1>Unreadable Heading</h1><p>Low contrast paragraph text</p></main>
        </body>
      </html>
    `);
    const results = await runAxe(page);
    expect(results.violations.map((v) => v.id)).toContain('color-contrast');
  });

  test('reports a missing <html lang> attribute (html-has-lang)', async ({ page }) => {
    await page.setContent(`
      <!doctype html>
      <html>
        <head><title>Missing lang test</title></head>
        <body><main><h1>Missing html lang</h1></main></body>
      </html>
    `);
    const results = await runAxe(page);
    expect(results.violations.map((v) => v.id)).toContain('html-has-lang');
  });
});
