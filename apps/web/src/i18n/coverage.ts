/**
 * Translation completeness and parity verifier for `ar`, `en`, and `fa`
 * (SPEC §8.2, §9: a check MUST fail when any translation key is missing).
 */

import { SUPPORTED_LOCALES, type SupportedLocale } from './direction';

export type CoverageIssueKind =
  | 'missing-locale'
  | 'missing-key'
  | 'extra-key'
  | 'empty-value'
  | 'invalid-type'
  | 'placeholder-mismatch';

export interface CoverageIssue {
  kind: CoverageIssueKind;
  locale: string;
  key?: string;
  message: string;
}

export interface CoverageReport {
  ok: boolean;
  referenceLocale: string;
  keyCount: number;
  localesChecked: string[];
  issues: CoverageIssue[];
}

export interface ValidateCataloguesOptions {
  referenceLocale?: string;
  requiredLocales?: readonly string[];
}

const DOUBLE_BRACE_PATTERN = /\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}/g;
const SINGLE_BRACE_PATTERN = /(?<!\{)\{\s*([A-Za-z0-9_.-]+)\s*\}(?!\})/g;

export function extractPlaceholders(template: string): string[] {
  const found = new Set<string>();
  for (const match of template.matchAll(DOUBLE_BRACE_PATTERN)) {
    if (match[1]) found.add(`{{${match[1]}}}`);
  }
  for (const match of template.matchAll(SINGLE_BRACE_PATTERN)) {
    if (match[1]) found.add(`{${match[1]}}`);
  }
  return [...found].sort();
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function validateCatalogues(
  catalogues: Readonly<Record<string, unknown>>,
  options: ValidateCataloguesOptions = {},
): CoverageReport {
  const referenceLocale = options.referenceLocale ?? 'en';
  const requiredLocales = options.requiredLocales ?? SUPPORTED_LOCALES;
  const issues: CoverageIssue[] = [];

  for (const locale of requiredLocales) {
    if (!(locale in catalogues) || !isPlainRecord(catalogues[locale])) {
      issues.push({
        kind: 'missing-locale',
        locale,
        message: `Missing or invalid translation catalogue for locale "${locale}".`,
      });
    }
  }

  const validLocales = requiredLocales.filter((locale) => isPlainRecord(catalogues[locale]));
  const referenceRaw = catalogues[referenceLocale];
  const referenceDict: Record<string, unknown> = isPlainRecord(referenceRaw) ? referenceRaw : {};
  const referenceKeys = new Set(Object.keys(referenceDict));
  const nonReferenceLocales = validLocales.filter((locale) => locale !== referenceLocale);

  // Detect keys present in every non-reference locale that were deleted from the reference locale.
  if (nonReferenceLocales.length > 0 && isPlainRecord(referenceRaw)) {
    const firstNonRef = catalogues[nonReferenceLocales[0]] as Record<string, unknown>;
    for (const candidateKey of Object.keys(firstNonRef)) {
      if (referenceKeys.has(candidateKey)) continue;
      const inAllNonRef = nonReferenceLocales.every((loc) =>
        Object.prototype.hasOwnProperty.call(catalogues[loc], candidateKey),
      );
      if (inAllNonRef) {
        issues.push({
          kind: 'missing-key',
          locale: referenceLocale,
          key: candidateKey,
          message: `Missing translation key "${candidateKey}" in "${referenceLocale}".`,
        });
      }
    }
  }

  // Validate reference values first.
  if (isPlainRecord(referenceRaw)) {
    for (const key of [...referenceKeys].sort()) {
      const value = referenceDict[key];
      if (typeof value !== 'string') {
        issues.push({
          kind: 'invalid-type',
          locale: referenceLocale,
          key,
          message: `Translation key "${key}" in "${referenceLocale}" must be a string (got ${typeof value}).`,
        });
      } else if (value.trim().length === 0) {
        issues.push({
          kind: 'empty-value',
          locale: referenceLocale,
          key,
          message: `Translation key "${key}" in "${referenceLocale}" is empty.`,
        });
      }
    }
  }

  // Validate every non-reference locale against the reference key set and placeholders.
  for (const locale of nonReferenceLocales) {
    const dict = catalogues[locale] as Record<string, unknown>;
    const localeKeys = new Set(Object.keys(dict));

    for (const refKey of [...referenceKeys].sort()) {
      if (!localeKeys.has(refKey)) {
        issues.push({
          kind: 'missing-key',
          locale,
          key: refKey,
          message: `Missing translation key "${refKey}" in "${locale}".`,
        });
        continue;
      }

      const value = dict[refKey];
      if (typeof value !== 'string') {
        issues.push({
          kind: 'invalid-type',
          locale,
          key: refKey,
          message: `Translation key "${refKey}" in "${locale}" must be a string (got ${typeof value}).`,
        });
        continue;
      }

      if (value.trim().length === 0) {
        issues.push({
          kind: 'empty-value',
          locale,
          key: refKey,
          message: `Translation key "${refKey}" in "${locale}" is empty.`,
        });
        continue;
      }

      const refValue = referenceDict[refKey];
      if (typeof refValue === 'string') {
        const expectedPlaceholders = extractPlaceholders(refValue);
        const actualPlaceholders = extractPlaceholders(value);
        if (expectedPlaceholders.join(',') !== actualPlaceholders.join(',')) {
          issues.push({
            kind: 'placeholder-mismatch',
            locale,
            key: refKey,
            message: `Placeholder mismatch for "${refKey}" in "${locale}": expected [${expectedPlaceholders.join(', ')}], got [${actualPlaceholders.join(', ')}].`,
          });
        }
      }
    }

    for (const key of [...localeKeys].sort()) {
      if (referenceKeys.has(key)) continue;
      const alreadyReportedAsMissingRef = issues.some(
        (issue) =>
          issue.kind === 'missing-key' &&
          issue.locale === referenceLocale &&
          issue.key === key,
      );
      if (!alreadyReportedAsMissingRef) {
        issues.push({
          kind: 'extra-key',
          locale,
          key,
          message: `Extra translation key "${key}" in "${locale}" is absent from reference "${referenceLocale}".`,
        });
      }
    }
  }

  return {
    ok: issues.length === 0,
    referenceLocale,
    keyCount: referenceKeys.size,
    localesChecked: [...validLocales],
    issues,
  };
}

export class TranslationCoverageError extends Error {
  readonly report: CoverageReport;

  constructor(report: CoverageReport) {
    const details = report.issues
      .map((issue) => `  [${issue.kind}] (${issue.locale}) ${issue.message}`)
      .join('\n');
    super(
      `Translation coverage check failed with ${report.issues.length} issue(s):\n${details}`,
    );
    this.name = 'TranslationCoverageError';
    this.report = report;
  }
}

export function assertCompleteCatalogues(
  catalogues: Readonly<Record<SupportedLocale, unknown>> | Readonly<Record<string, unknown>>,
  options?: ValidateCataloguesOptions,
): CoverageReport {
  const report = validateCatalogues(catalogues, options);
  if (!report.ok) {
    throw new TranslationCoverageError(report);
  }
  return report;
}
