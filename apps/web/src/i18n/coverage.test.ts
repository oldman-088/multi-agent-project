import { execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it, vi } from 'vitest';
import { TRANSLATIONS } from '../../../../frontend/src/i18n/translations';
import {
  CATALOGUES,
  SUPPORTED_LOCALES,
  TranslationCoverageError,
  ar,
  assertCompleteCatalogues,
  createTranslator,
  en,
  extractPlaceholders,
  fa,
  validateCatalogues,
} from './index';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '..', '..', '..', '..');
const cliScriptPath = join(repoRoot, 'scripts', 'check-i18n.mjs');

describe('apps/web/src/i18n translation completeness (ar, en, fa)', () => {
  it('ships complete, non-empty ar, en, and fa catalogues with zero missing keys', () => {
    const report = assertCompleteCatalogues(CATALOGUES);
    expect(report.ok).toBe(true);
    expect(report.issues).toEqual([]);
    expect(report.localesChecked).toEqual(['ar', 'en', 'fa']);
    expect(report.keyCount).toBeGreaterThanOrEqual(66);
  });

  it('stays in 1:1 key and value parity with frontend/src/i18n/translations.ts', () => {
    for (const locale of SUPPORTED_LOCALES) {
      expect(Object.keys(CATALOGUES[locale]).sort()).toEqual(
        Object.keys(TRANSLATIONS[locale]).sort(),
      );
      expect(CATALOGUES[locale]).toEqual(TRANSLATIONS[locale]);
    }
  });

  it('fails when a translation key is missing in Arabic (ar)', () => {
    const { navDashboard: _removed, ...incompleteAr } = ar;
    const report = validateCatalogues({ ar: incompleteAr, en, fa });

    expect(report.ok).toBe(false);
    expect(report.issues).toContainEqual(
      expect.objectContaining({
        kind: 'missing-key',
        locale: 'ar',
        key: 'navDashboard',
      }),
    );
    expect(() => assertCompleteCatalogues({ ar: incompleteAr, en, fa })).toThrowError(
      TranslationCoverageError,
    );
  });

  it('fails when a translation key is missing in Persian (fa)', () => {
    const { connectionsHeading: _removed, ...incompleteFa } = fa;
    const report = validateCatalogues({ ar, en, fa: incompleteFa });

    expect(report.ok).toBe(false);
    expect(report.issues).toContainEqual(
      expect.objectContaining({
        kind: 'missing-key',
        locale: 'fa',
        key: 'connectionsHeading',
      }),
    );
    expect(() => assertCompleteCatalogues({ ar, en, fa: incompleteFa })).toThrow(
      /connectionsHeading/,
    );
  });

  it('fails when a translation key is deleted from the English (en) reference catalogue', () => {
    const { approvalsHeading: _removed, ...incompleteEn } = en;
    const report = validateCatalogues({ ar, en: incompleteEn, fa });

    expect(report.ok).toBe(false);
    expect(report.issues).toContainEqual(
      expect.objectContaining({
        kind: 'missing-key',
        locale: 'en',
        key: 'approvalsHeading',
      }),
    );
  });

  it('fails when an entire locale catalogue is missing', () => {
    const report = validateCatalogues({ ar, en });
    expect(report.ok).toBe(false);
    expect(report.issues).toContainEqual(
      expect.objectContaining({
        kind: 'missing-locale',
        locale: 'fa',
      }),
    );
  });

  it('fails on empty, whitespace-only, non-string, and extra keys', () => {
    const report = validateCatalogues({
      en: { a: 'Hello', b: 'World', c: 'Ready' },
      ar: { a: '   ', b: 42, c: 'جاهز' },
      fa: { a: 'سلام', b: 'جهان', c: 'آماده', strayKey: 'اضافی' },
    });

    expect(report.ok).toBe(false);
    expect(report.issues.map((i) => `${i.kind}:${i.locale}:${i.key}`)).toEqual(
      expect.arrayContaining([
        'empty-value:ar:a',
        'invalid-type:ar:b',
        'extra-key:fa:strayKey',
      ]),
    );
  });

  it('detects placeholder mismatches for both {{double}} and {single} tokens', () => {
    expect(extractPlaceholders('Timeout after {{seconds}}s for {agent}')).toEqual([
      '{agent}',
      '{{seconds}}',
    ]);

    const report = validateCatalogues({
      en: { timeout: 'Timed out after {{seconds}}s for {agent}' },
      ar: { timeout: 'انتهت المهلة بعد {{seconds}} ثانية للوكيل {agent}' },
      fa: { timeout: 'مهلت زمانی برای {agent} به پایان رسید' },
    });

    expect(report.ok).toBe(false);
    expect(report.issues).toContainEqual(
      expect.objectContaining({
        kind: 'placeholder-mismatch',
        locale: 'fa',
        key: 'timeout',
      }),
    );
  });

  it('createTranslator names both the active language and missing locale, throwing in dev and degrading in prod', () => {
    const devTranslateFa = createTranslator('fa', { throwOnMissingKey: true });
    expect(devTranslateFa('navDashboard')).toBe('مرکز فرماندهی');
    expect(() => devTranslateFa('nonExistentKey')).toThrow(
      /missing translation key "nonExistentKey" in fa, ar \(active language: "fa"\)/,
    );

    const onMissingKey = vi.fn();
    const prodTranslateFa = createTranslator('fa', {
      throwOnMissingKey: false,
      onMissingKey,
    });
    expect(prodTranslateFa('nonExistentKey')).toBe('nonExistentKey');
    expect(onMissingKey).toHaveBeenCalledWith(
      expect.stringContaining('active language: "fa"'),
      'nonExistentKey',
      'fa',
    );
  });

  it('CLI scripts/check-i18n.mjs exits 0 on complete catalogues and exits 1 when a key is missing', () => {
    const okOutput = execFileSync(process.execPath, [cliScriptPath], {
      encoding: 'utf8',
    });
    expect(okOutput).toContain('check-i18n: OK');

    const tempDir = mkdtempSync(join(tmpdir(), 'i18n-missing-key-'));
    try {
      const { navChat: _dropped, ...brokenFa } = fa;
      writeFileSync(join(tempDir, 'ar.json'), JSON.stringify(ar, null, 2));
      writeFileSync(join(tempDir, 'en.json'), JSON.stringify(en, null, 2));
      writeFileSync(join(tempDir, 'fa.json'), JSON.stringify(brokenFa, null, 2));

      let exitStatus = 0;
      let stderrOutput = '';
      try {
        execFileSync(process.execPath, [cliScriptPath, '--locales-dir', tempDir], {
          encoding: 'utf8',
          stdio: 'pipe',
        });
      } catch (err) {
        const execErr = err as { status?: number; stderr?: string };
        exitStatus = execErr.status ?? 1;
        stderrOutput = String(execErr.stderr ?? '');
      }

      expect(exitStatus).toBe(1);
      expect(stderrOutput).toContain('check-i18n: FAILED');
      expect(stderrOutput).toContain('[missing-key] (fa)');
      expect(stderrOutput).toContain('navChat');
    } finally {
      rmSync(tempDir, { recursive: true, force: true });
    }
  });
});
