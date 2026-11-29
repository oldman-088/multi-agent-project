#!/usr/bin/env node
/**
 * CLI translation completeness gate for `ar`, `en`, and `fa` (SPEC §8.2, §9).
 *
 * Verifies:
 *   1. `apps/web/src/i18n/locales/{ar,en,fa}.json` exist, parse cleanly, and
 *      have 100% key, non-empty string, and placeholder parity;
 *   2. when run against the repository default locales directory, the three
 *      JSON catalogues also stay in 1:1 key/value parity with the active
 *      frontend dictionary in `frontend/src/i18n/translations.ts`.
 *
 * Uses Node.js built-ins only so it runs cleanly on Node 20+ without flags.
 * Exits with status 1 whenever any key is missing, empty, extra, or mismatched.
 */

import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '..');
const defaultLocalesDir = join(repoRoot, 'apps', 'web', 'src', 'i18n', 'locales');
const frontendTranslationsPath = join(repoRoot, 'frontend', 'src', 'i18n', 'translations.ts');

const SUPPORTED_LOCALES = ['ar', 'en', 'fa'];
const REFERENCE_LOCALE = 'en';

function parseArgs(argv) {
  let localesDir = defaultLocalesDir;
  let jsonOutput = false;
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--locales-dir' && argv[i + 1]) {
      localesDir = resolve(argv[i + 1]);
      i += 1;
    } else if (arg === '--json') {
      jsonOutput = true;
    }
  }
  return {
    localesDir,
    jsonOutput,
    checkFrontendParity: localesDir === defaultLocalesDir,
  };
}

function extractPlaceholders(template) {
  const found = new Set();
  for (const match of template.matchAll(/\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}/g)) {
    if (match[1]) found.add(`{{${match[1]}}}`);
  }
  for (const match of template.matchAll(/(?<!\{)\{\s*([A-Za-z0-9_.-]+)\s*\}(?!\})/g)) {
    if (match[1]) found.add(`{${match[1]}}`);
  }
  return [...found].sort();
}

function isPlainObject(value) {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function parseFrontendTranslations(source) {
  const out = {};
  for (const locale of SUPPORTED_LOCALES) {
    const blockRegex = new RegExp(`\\b${locale}:\\s*\\{([\\s\\S]*?)\\n\\s*\\},`, 'm');
    const blockMatch = source.match(blockRegex);
    if (!blockMatch) continue;
    const entries = {};
    const entryRegex = /^\s*([A-Za-z0-9_]+):\s*'((?:\\'|[^'])*)',?\s*$/gm;
    for (const m of blockMatch[1].matchAll(entryRegex)) {
      entries[m[1]] = m[2].replace(/\\'/g, "'");
    }
    out[locale] = entries;
  }
  return out;
}

const { localesDir, jsonOutput, checkFrontendParity } = parseArgs(process.argv.slice(2));
const issues = [];
const catalogues = {};

for (const locale of SUPPORTED_LOCALES) {
  const filePath = join(localesDir, `${locale}.json`);
  if (!existsSync(filePath)) {
    issues.push({
      kind: 'missing-locale',
      locale,
      message: `Missing locale file: ${filePath}`,
    });
    continue;
  }
  try {
    const parsed = JSON.parse(readFileSync(filePath, 'utf8'));
    if (!isPlainObject(parsed)) {
      issues.push({
        kind: 'missing-locale',
        locale,
        message: `Locale file ${filePath} must contain a JSON object.`,
      });
      continue;
    }
    catalogues[locale] = parsed;
  } catch (err) {
    issues.push({
      kind: 'missing-locale',
      locale,
      message: `Invalid JSON in ${filePath}: ${err.message}`,
    });
  }
}

const validLocales = SUPPORTED_LOCALES.filter((loc) => isPlainObject(catalogues[loc]));
const refDict = catalogues[REFERENCE_LOCALE] ?? {};
const refKeys = new Set(Object.keys(refDict));
const nonRefLocales = validLocales.filter((loc) => loc !== REFERENCE_LOCALE);

if (nonRefLocales.length > 0 && isPlainObject(catalogues[REFERENCE_LOCALE])) {
  const firstNonRef = catalogues[nonRefLocales[0]];
  for (const key of Object.keys(firstNonRef)) {
    if (refKeys.has(key)) continue;
    if (nonRefLocales.every((loc) => Object.prototype.hasOwnProperty.call(catalogues[loc], key))) {
      issues.push({
        kind: 'missing-key',
        locale: REFERENCE_LOCALE,
        key,
        message: `Missing translation key "${key}" in "${REFERENCE_LOCALE}".`,
      });
    }
  }
}

if (isPlainObject(catalogues[REFERENCE_LOCALE])) {
  for (const key of [...refKeys].sort()) {
    const val = refDict[key];
    if (typeof val !== 'string') {
      issues.push({
        kind: 'invalid-type',
        locale: REFERENCE_LOCALE,
        key,
        message: `Key "${key}" in "${REFERENCE_LOCALE}" must be a string.`,
      });
    } else if (val.trim().length === 0) {
      issues.push({
        kind: 'empty-value',
        locale: REFERENCE_LOCALE,
        key,
        message: `Key "${key}" in "${REFERENCE_LOCALE}" is empty.`,
      });
    }
  }
}

for (const locale of nonRefLocales) {
  const dict = catalogues[locale];
  const localeKeys = new Set(Object.keys(dict));

  for (const key of [...refKeys].sort()) {
    if (!localeKeys.has(key)) {
      issues.push({
        kind: 'missing-key',
        locale,
        key,
        message: `Missing translation key "${key}" in "${locale}".`,
      });
      continue;
    }
    const val = dict[key];
    if (typeof val !== 'string') {
      issues.push({
        kind: 'invalid-type',
        locale,
        key,
        message: `Key "${key}" in "${locale}" must be a string.`,
      });
      continue;
    }
    if (val.trim().length === 0) {
      issues.push({
        kind: 'empty-value',
        locale,
        key,
        message: `Key "${key}" in "${locale}" is empty.`,
      });
      continue;
    }
    if (typeof refDict[key] === 'string') {
      const expected = extractPlaceholders(refDict[key]);
      const actual = extractPlaceholders(val);
      if (expected.join(',') !== actual.join(',')) {
        issues.push({
          kind: 'placeholder-mismatch',
          locale,
          key,
          message: `Placeholders for "${key}" in "${locale}": expected [${expected.join(', ')}], got [${actual.join(', ')}].`,
        });
      }
    }
  }

  for (const key of [...localeKeys].sort()) {
    if (refKeys.has(key)) continue;
    const isMissingRef = issues.some(
      (i) => i.kind === 'missing-key' && i.locale === REFERENCE_LOCALE && i.key === key,
    );
    if (!isMissingRef) {
      issues.push({
        kind: 'extra-key',
        locale,
        key,
        message: `Extra translation key "${key}" in "${locale}" not in "${REFERENCE_LOCALE}".`,
      });
    }
  }
}

if (checkFrontendParity && existsSync(frontendTranslationsPath)) {
  const frontendCatalogues = parseFrontendTranslations(
    readFileSync(frontendTranslationsPath, 'utf8'),
  );
  for (const locale of SUPPORTED_LOCALES) {
    const jsonDict = catalogues[locale];
    const feDict = frontendCatalogues[locale];
    if (!jsonDict || !feDict) continue;
    for (const key of Object.keys(feDict).sort()) {
      if (!Object.prototype.hasOwnProperty.call(jsonDict, key)) {
        issues.push({
          kind: 'missing-key',
          locale,
          key,
          message: `Key "${key}" exists in frontend/src/i18n/translations.ts (${locale}) but is missing from apps/web/src/i18n/locales/${locale}.json.`,
        });
      } else if (jsonDict[key] !== feDict[key]) {
        issues.push({
          kind: 'parity-mismatch',
          locale,
          key,
          message: `Value drift for "${key}" (${locale}) between apps/web/src/i18n/locales/${locale}.json and frontend/src/i18n/translations.ts.`,
        });
      }
    }
    for (const key of Object.keys(jsonDict).sort()) {
      if (!Object.prototype.hasOwnProperty.call(feDict, key)) {
        issues.push({
          kind: 'extra-key',
          locale,
          key,
          message: `Key "${key}" in apps/web/src/i18n/locales/${locale}.json is absent from frontend/src/i18n/translations.ts (${locale}).`,
        });
      }
    }
  }
}

if (jsonOutput) {
  console.log(
    JSON.stringify(
      {
        ok: issues.length === 0,
        keyCount: refKeys.size,
        locales: SUPPORTED_LOCALES,
        issues,
      },
      null,
      2,
    ),
  );
} else if (issues.length === 0) {
  console.log(
    `check-i18n: OK — ${refKeys.size} keys complete and verified across ${SUPPORTED_LOCALES.join(', ')}.`,
  );
} else {
  console.error(`check-i18n: FAILED — ${issues.length} issue(s) found:`);
  for (const issue of issues) {
    console.error(`  [${issue.kind}] (${issue.locale}) ${issue.message}`);
  }
}

process.exit(issues.length === 0 ? 0 : 1);
