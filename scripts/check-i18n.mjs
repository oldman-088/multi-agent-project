#!/usr/bin/env node
/**
 * Tri-locale (ar / en / fa) completeness and UI-copy gate for SPEC §8.2 / §9.
 *
 * "A test fails if any translation key is missing in any locale" is only half of
 * the promise: a screen is covered when every string it renders comes from a key
 * that all three catalogues define. This script checks both halves.
 *
 * Catalogue rules (against `apps/web/src/i18n/locales/{ar,en,fa}.json`):
 *   1. the three locale files exist, parse, and hold a flat string map;
 *   2. 100% key parity, no empty value, and `{{token}}`/`{token}` placeholder
 *      parity against the `en` reference;
 *   3. `frontend/src/i18n/translations.ts` — the dictionary the app actually
 *      renders — stays in 1:1 key *and* value parity with those JSON files;
 *   4. no locale borrows another language's copy: `en` holds no Arabic-script
 *      text, `ar`/`fa` hold no English prose (technical tokens such as `READY`
 *      or `NEXUS` excepted), and `ar`/`fa` values are really RTL text.
 *
 * UI-copy rules (against `frontend/src`):
 *   5. every rendered JSX text node and every translatable attribute
 *      (`aria-label`, `placeholder`, `title`, `alt`) is a `t(…)`/`translate(…)`
 *      call — a hard-coded English literal fails the gate;
 *   6. every `t('key')` used by the UI exists in all three catalogues;
 *   7. no catalogue key is dead copy that no screen renders (`unused-key`);
 *   8. RTL is derived, never hard-coded: no `dir="rtl"` literal, and every
 *      `.ltr-island` carries `dir="ltr"` so a Latin island stays isolated.
 *
 * A genuine exception is allowed with a `// i18n-audit: allow <reason>` comment on
 * the same line or the line above (used for ISO 639 endonyms and for a transport
 * diagnostic the UI renders through a key). Suppressing an offender without a
 * reason is itself a failure, so exceptions stay reviewable.
 *
 * Uses Node.js built-ins only, so it runs on any host without `npm ci` and can
 * be wired into the always-run CI job. Exits 1 on the first issue.
 *
 * Flags:
 *   --locales-dir DIR     catalogue directory to validate (default: repo locales)
 *   --frontend-src DIR    UI source root to audit   (default: frontend/src)
 *   --skip-ui-audit       catalogue rules only
 *   --json                machine-readable report on stdout
 */

import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '..');
const defaultLocalesDir = join(repoRoot, 'apps', 'web', 'src', 'i18n', 'locales');
const defaultFrontendSrc = join(repoRoot, 'frontend', 'src');
const frontendTranslationsPath = join(repoRoot, 'frontend', 'src', 'i18n', 'translations.ts');

const SUPPORTED_LOCALES = ['ar', 'en', 'fa'];
const RTL_LOCALES = ['ar', 'fa'];
const REFERENCE_LOCALE = 'en';
const SUPPRESSION_MARKER = 'i18n-audit: allow';

/**
 * Words that are legitimately Latin inside an Arabic or Persian interface: product
 * names, protocol states and keyboard modifiers. Anything else is a leak.
 */
const TECHNICAL_TOKENS = new Set([
  'nexus',
  'ready',
  'ai',
  'api',
  'url',
  'id',
  'ok',
  'rtl',
  'ltr',
  'esc',
  'tab',
  'enter',
  'shift',
  'ctrl',
  'alt',
  'meta',
  'json',
  'http',
  'https',
  'websocket',
  'token',
  'meta',
  'control',
]);

/** Attribute names whose value is copy the user reads (and a screen reader speaks). */
const TRANSLATABLE_ATTRIBUTES = ['aria-label', 'aria-description', 'placeholder', 'title', 'alt'];

/** Directories/files that are not screens: tests, harnesses and the catalogue itself. */
function isAuditExcluded(relativePath) {
  return (
    relativePath.includes('__tests__') ||
    /\.(test|spec)\.[tm]sx?$/.test(relativePath) ||
    relativePath.startsWith('test/') ||
    relativePath === 'i18n/translations.ts' ||
    relativePath.endsWith('.d.ts')
  );
}

function parseArgs(argv) {
  let localesDir = defaultLocalesDir;
  let frontendSrcDir = defaultFrontendSrc;
  let jsonOutput = false;
  let skipUiAudit = false;
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--locales-dir' && argv[i + 1]) {
      localesDir = resolve(argv[++i]);
    } else if (arg === '--frontend-src' && argv[i + 1]) {
      frontendSrcDir = resolve(argv[++i]);
    } else if (arg === '--skip-ui-audit') {
      skipUiAudit = true;
    } else if (arg === '--json') {
      jsonOutput = true;
    }
  }
  return {
    localesDir,
    frontendSrcDir,
    jsonOutput,
    skipUiAudit,
    checkFrontendParity: localesDir === defaultLocalesDir,
    auditRealUi: frontendSrcDir === defaultFrontendSrc,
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

/** Arabic-script range: covers the Arabic and Persian letters used by `ar`/`fa`. */
const ARABIC_SCRIPT = /[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]/;
const LATIN_WORD = /[A-Za-z\u00C0-\u024F]{2,}/g;

function latinWords(text) {
  return (text.match(LATIN_WORD) ?? []).map((word) => word.toLowerCase());
}

function isKeyCombo(text) {
  const trimmed = text.trim();
  if (!/[+/]/.test(trimmed)) return false;
  return trimmed
    .split(/[+/]/)
    .every((part) => /^[A-Za-z⌘⌥√˙†]\s*$|^\s*[A-Za-z⌘⌥√˙†]$/.test(part));
}

/** Developer diagnostics and payload strings are not interface copy. */
function isNonCopyContext(line) {
  return (
    /\bthrow\s+new\s+\w*Error\(/.test(line) ||
    /\bconsole\.(error|warn|log|info|debug)\(/.test(line) ||
    /^\s*(?:import|export)\b/.test(line) ||
    /\bJSON\.(parse|stringify)\(/.test(line) ||
    /\b(localStorage|sessionStorage)\.(get|set|remove)Item\(/.test(line)
  );
}

/**
 * True when a literal is prose a user reads: an uppercase-initial phrase of two or
 * more alphabetic words that is not a keyboard-combo hint or a technical token.
 */
function looksLikeUiProse(literal) {
  const trimmed = literal.trim();
  if (!/^[A-Z]/.test(trimmed)) return false;
  if (!/\s/.test(trimmed)) return false;
  if (isKeyCombo(trimmed)) return false;
  // ARIA `keyshortcuts` values ('Control+K Meta+K') and similar technical forms.
  if (/^[A-Za-z]+\+[A-Za-z]+(\s+[A-Za-z]+\+[A-Za-z]+)*$/.test(trimmed)) return false;
  // Hyphenated identifiers ('Content-Type') are protocol/header names, not copy.
  if (/^[A-Za-z]+(-[A-Za-z0-9]+)+$/.test(trimmed)) return false;
  if (/[A-Z]{3,}/.test(literal) && /^[A-Z ]+$/.test(literal.trim())) return false;
  const words = literal.split(/[^A-Za-z\u00C0-\u024F']+/).filter((word) => word.length > 1);
  if (words.length < 2) return false;
  if (words.every((word) => TECHNICAL_TOKENS.has(word.toLowerCase()))) return false;
  return true;
}

/**
 * Returns the JSX bodies of a `.tsx` file: the text between each `return (` and its
 * matching `)`. Restricting the rendered-text rule to those regions is what keeps
 * TypeScript generics (`useState<Status>('loading')`) from reading as copy.
 */
function jsxRegions(source) {
  const regions = [];
  const re = /\breturn\s*\(/g;
  for (const match of source.matchAll(re)) {
    let depth = 1;
    let i = match.index + match[0].length;
    let quote = null;
    while (i < source.length && depth > 0) {
      const ch = source[i];
      if (quote) {
        if (ch === '\\') i += 1;
        else if (ch === quote) quote = null;
      } else if (ch === "'" || ch === '"' || ch === '`') {
        quote = ch;
      } else if (ch === '(') {
        depth += 1;
      } else if (ch === ')') {
        depth -= 1;
      }
      i += 1;
    }
    if (depth === 0) regions.push({ start: match.index + match[0].length, text: source.slice(match.index + match[0].length, i - 1) });
  }
  return regions;
}

/** Removes every balanced `{ … }` group (JSX expressions, comments) from a source. */
function stripBraceGroups(source) {
  let out = '';
  let depth = 0;
  let quote = null;
  for (let i = 0; i < source.length; i += 1) {
    const ch = source[i];
    if (quote) {
      if (ch === '\\') {
        i += 1;
      } else if (ch === quote) {
        quote = null;
      }
      if (depth === 0) out += ' ';
      continue;
    }
    if (ch === "'" || ch === '"' || ch === '`') {
      quote = ch;
      if (depth === 0) out += ' ';
      continue;
    }
    if (ch === '{') {
      depth += 1;
      continue;
    }
    if (ch === '}') {
      depth = Math.max(0, depth - 1);
      continue;
    }
    if (depth === 0) out += ch;
  }
  return out;
}

function lineOf(source, index) {
  return source.slice(0, index).split('\n').length;
}

function linesOf(source) {
  return source.split('\n');
}

/** Lines excused by an `i18n-audit: allow <reason>` comment (same line or above). */
function suppressedLines(source) {
  const lines = linesOf(source);
  const suppressed = new Set();
  const reasonless = [];
  lines.forEach((line, i) => {
    const marker = line.indexOf(SUPPRESSION_MARKER);
    if (marker === -1) return;
    const reason = line
      .slice(marker + SUPPRESSION_MARKER.length)
      // A JSX suppression is written as {/* i18n-audit: allow <reason> */}; the
      // comment terminators are not part of the reason.
      .replace(/\s*\*\/\s*\}?\s*$/, '')
      .trim();
    if (!reason) reasonless.push(i + 1);
    suppressed.add(i);
    suppressed.add(i + 1);
  });
  return { suppressed, reasonless };
}

/** All single/double-quoted literals with their offsets, comments excluded. */
function stringLiterals(source) {
  const found = [];
  let i = 0;
  let quote = null;
  let current = '';
  let start = 0;
  while (i < source.length) {
    const ch = source[i];
    if (quote) {
      if (ch === '\\') {
        current += ch + (source[i + 1] ?? '');
        i += 2;
        continue;
      }
      if (ch === quote) {
        found.push({ value: current.replace(/\\'/g, "'"), index: start });
        quote = null;
        current = '';
        i += 1;
        continue;
      }
      if (ch === '\n') {
        // A quoted literal never spans a line in this codebase; recover cleanly.
        quote = null;
        current = '';
      } else {
        current += ch;
      }
      i += 1;
      continue;
    }
    if (ch === '/' && source[i + 1] === '/') {
      while (i < source.length && source[i] !== '\n') i += 1;
      continue;
    }
    if (ch === '/' && source[i + 1] === '*') {
      const end = source.indexOf('*/', i + 2);
      i = end === -1 ? source.length : end + 2;
      continue;
    }
    if (ch === "'" || ch === '"') {
      quote = ch;
      start = i + 1;
      current = '';
      i += 1;
      continue;
    }
    if (ch === '`') {
      const end = source.indexOf('`', i + 1);
      i = end === -1 ? source.length : end + 1;
      continue;
    }
    i += 1;
  }
  return found;
}

function walkSources(dir) {
  const out = [];
  if (!existsSync(dir)) return out;
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) {
      out.push(...walkSources(full));
    } else if (/\.(ts|tsx)$/.test(name)) {
      out.push(full);
    }
  }
  return out.sort();
}

/* ------------------------------------------------------------------ */
/* Catalogue rules                                                     */
/* ------------------------------------------------------------------ */

function validateCatalogues(catalogues) {
  const issues = [];
  const refDict = catalogues[REFERENCE_LOCALE] ?? {};
  const refKeys = new Set(Object.keys(refDict));
  const validLocales = SUPPORTED_LOCALES.filter((loc) => isPlainObject(catalogues[loc]));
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

  const checkValue = (locale, key, val) => {
    if (typeof val !== 'string') {
      issues.push({
        kind: 'invalid-type',
        locale,
        key,
        message: `Key "${key}" in "${locale}" must be a string.`,
      });
      return;
    }
    if (val.trim().length === 0) {
      issues.push({
        kind: 'empty-value',
        locale,
        key,
        message: `Key "${key}" in "${locale}" is empty.`,
      });
      return;
    }
    // Rule 4: a locale must not borrow another language's copy.
    const arabic = ARABIC_SCRIPT.test(val);
    if (locale === REFERENCE_LOCALE && arabic) {
      issues.push({
        kind: 'script-mismatch',
        locale,
        key,
        message: `Key "${key}" in "en" contains Arabic-script text (${val}); the English catalogue must hold English copy only.`,
      });
    }
    if (RTL_LOCALES.includes(locale)) {
      if (!arabic) {
        issues.push({
          kind: 'script-mismatch',
          locale,
          key,
          message: `Key "${key}" in "${locale}" holds no Arabic-script text ("${val}"): the value was probably never translated.`,
        });
      }
      const foreign = latinWords(val.replace(/\([^()]*\)/g, ' ')).filter(
        (word) => !TECHNICAL_TOKENS.has(word),
      );
      if (foreign.length > 0) {
        issues.push({
          kind: 'script-mismatch',
          locale,
          key,
          message: `Key "${key}" in "${locale}" leaks untranslated English (${foreign.join(', ')}).`,
        });
      }
    }
  };

  if (isPlainObject(catalogues[REFERENCE_LOCALE])) {
    for (const key of [...refKeys].sort()) checkValue(REFERENCE_LOCALE, key, refDict[key]);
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
      checkValue(locale, key, dict[key]);
      if (typeof refDict[key] === 'string') {
        const expected = extractPlaceholders(refDict[key]);
        const actual = extractPlaceholders(typeof dict[key] === 'string' ? dict[key] : '');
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

  return { issues, refKeys };
}

/* ------------------------------------------------------------------ */
/* UI-copy audit (rules 5-8)                                           */
/* ------------------------------------------------------------------ */

function auditUiCopy({ frontendSrcDir, frontendCatalogues, keyUniverse }) {
  const issues = [];
  const files = walkSources(frontendSrcDir).filter(
    (full) => !isAuditExcluded(relative(frontendSrcDir, full)),
  );
  const usedKeys = new Set();

  for (const full of files) {
    const rel = relative(frontendSrcDir, full);
    const source = readFileSync(full, 'utf8');
    const { suppressed, reasonless } = suppressedLines(source);
    const lines = linesOf(source);
    const stripped = stripBraceGroups(source);

    for (const line of reasonless) {
      issues.push({
        kind: 'untranslated-ui-string',
        locale: 'en',
        file: rel,
        line,
        key: undefined,
        message: `An \`${SUPPRESSION_MARKER}\` comment must state the reason it excuses untranslated copy.`,
      });
    }

    // Rule 5a — rendered JSX text nodes, inside the returned markup only.
    const regions = rel.endsWith('.tsx')
      ? jsxRegions(source).map((region) => ({
          start: region.start,
          text: stripBraceGroups(region.text),
        }))
      : [];
    for (const region of regions) {
      for (const match of region.text.matchAll(/>([^<>]+)</g)) {
        const text = match[1].replace(/\s+/g, ' ').trim();
        if (!text || !/[A-Za-z]/.test(text)) continue;
        const line = lineOf(source, region.start + match.index + 1);
        if (suppressed.has(line - 1)) continue;
        // A keyboard hint such as `(Ctrl+K)` or `⌘ + K` is universal notation, not
        // translatable prose: remove every `X+Y` combo, then read what survives.
        const residual = text
          .replace(/[A-Za-z\u2318\u2325\u2303]+\s*[+/]\s*[A-Za-z\u2318\u2325\u2303]+/g, ' ')
          .replace(/[^A-Za-z]/g, ' ');
        const words = residual.split(/\s+/).filter((word) => word.length > 0);
        if (words.length === 0) continue;
        if (words.every((word) => TECHNICAL_TOKENS.has(word.toLowerCase()))) continue;
        issues.push({
          kind: 'untranslated-ui-string',
          locale: 'en',
          file: rel,
          line,
          message: `Rendered text "${text}" is hard-coded; move it into the three catalogues and render it through t('…').`,
        });
      }
    }

    // Rule 5b — translatable attributes must be expressions, not literals.
    for (const attr of TRANSLATABLE_ATTRIBUTES) {
      const re = new RegExp(`${attr}\\s*=\\s*"([^"]*)"`, 'g');
      for (const match of source.matchAll(re)) {
        const value = match[1];
        if (!value.trim() || !/[A-Za-z]/.test(value)) continue;
        const line = lineOf(source, match.index);
        if (suppressed.has(line - 1)) continue;
        const trimmed = value.trim();
        const singleCapitalizedWord = /^[A-Z][A-Za-zÀ-ɩ]+$/.test(trimmed);
        if (isKeyCombo(trimmed)) continue;
        if (latinWords(trimmed).every((word) => TECHNICAL_TOKENS.has(word))) continue;
        if (!looksLikeUiProse(trimmed) && !singleCapitalizedWord) continue;
        issues.push({
          kind: 'untranslated-attribute',
          locale: 'en',
          file: rel,
          line,
          message: `Hard-coded ${attr}="${value}"; use {t('…')} so screen readers announce it in Arabic and Persian too.`,
        });
      }
    }

    // Rule 5c — hard-coded prose anywhere in a screen (error fallbacks included).
    for (const literal of stringLiterals(source)) {
      if (!looksLikeUiProse(literal.value)) continue;
      const line = lineOf(source, literal.index);
      if (suppressed.has(line - 1)) continue;
      const contextLine = lines[line - 1] ?? '';
      if (isNonCopyContext(contextLine)) continue;
      issues.push({
        kind: 'untranslated-ui-string',
        locale: 'en',
        file: rel,
        line,
        message: `Hard-coded copy "${literal.value}"; it must come from the ar/en/fa catalogues.`,
      });
    }

    // Rules 6 + 7 — collect the keys the UI asks for.
    for (const match of source.matchAll(/\bt\(\s*['"`]([A-Za-z0-9_]+)['"`]\s*[,)]/g)) {
      usedKeys.add(match[1]);
    }
    for (const match of source.matchAll(/translationKey[^A-Za-z0-9]{0,4}['"]([A-Za-z0-9_]+)['"]/g)) {
      usedKeys.add(match[1]);
    }

    // Rule 8 — direction is derived, and every Latin island is marked.
    const rtlLiteral = /dir\s*=\s*"rtl"/.exec(source);
    if (rtlLiteral) {
      issues.push({
        kind: 'direction-hardcoded',
        locale: 'en',
        file: rel,
        line: lineOf(source, rtlLiteral.index),
        message:
          'dir="rtl" is hard-coded; the document direction must follow the active locale (LOCALE_DIR / applyDocumentLanguage) so it cannot drift from the language.',
      });
    }
    lines.forEach((line, i) => {
      if (!line.includes('ltr-island')) return;
      const block = lines.slice(i, Math.min(lines.length, i + 4)).join(' ');
      if (!block.includes('dir="ltr"')) {
        issues.push({
          kind: 'island-missing-dir',
          locale: 'en',
          file: rel,
          line: i + 1,
          message: 'A `.ltr-island` must carry dir="ltr" so a Latin run keeps its own direction inside RTL text.',
        });
      }
    });
  }

  // Rule 6 — every key the UI names must exist in all three catalogues.
  for (const key of [...usedKeys].sort()) {
    for (const locale of SUPPORTED_LOCALES) {
      if (!Object.prototype.hasOwnProperty.call(frontendCatalogues[locale] ?? {}, key)) {
        issues.push({
          kind: 'missing-key',
          locale,
          key,
          message: `The UI renders t('${key}') but "${locale}" has no such key.`,
        });
      }
    }
  }

  // Rule 7 — no dead copy. A key nobody renders is untested drift waiting to happen.
  if (keyUniverse.size > 0 && files.length > 0) {
    const sources = files.map((full) => readFileSync(full, 'utf8')).join('\n');
    for (const key of [...keyUniverse].sort()) {
      // A key counts as rendered when a screen names it as a string literal —
      // `t('key')`, an entry of a `labelKey` union, or a translation-key table.
      const referenced = new RegExp(`['"\`]${key}['"\`]`).test(sources);
      if (!referenced) {
        issues.push({
          kind: 'unused-key',
          locale: REFERENCE_LOCALE,
          key,
          message: `Key "${key}" is defined in every catalogue but no screen renders it; delete it or wire it up.`,
        });
      }
    }
  }

  return { issues, usedKeys };
}

/* ------------------------------------------------------------------ */
/* CLI                                                               */
/* ------------------------------------------------------------------ */

const {
  localesDir,
  frontendSrcDir,
  jsonOutput,
  skipUiAudit,
  checkFrontendParity,
  auditRealUi,
} = parseArgs(process.argv.slice(2));

const issues = [];
const catalogues = {};

for (const locale of SUPPORTED_LOCALES) {
  const filePath = join(localesDir, `${locale}.json`);
  if (!existsSync(filePath)) {
    issues.push({ kind: 'missing-locale', locale, message: `Missing locale file: ${filePath}` });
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

const catalogueResult = validateCatalogues(catalogues);
issues.push(...catalogueResult.issues);

let frontendCatalogues = {};
if (existsSync(frontendTranslationsPath)) {
  frontendCatalogues = parseFrontendTranslations(readFileSync(frontendTranslationsPath, 'utf8'));
}

if (checkFrontendParity && Object.keys(frontendCatalogues).length > 0) {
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

let usedKeyCount = 0;
if (!skipUiAudit) {
  // Against the real tree the app renders `frontend/src/i18n/translations.ts`, so
  // that dictionary is the key universe. A caller that points `--frontend-src`
  // somewhere else (the negative-control fixture) gets the JSON catalogues only.
  const auditDictionary = auditRealUi
    ? frontendCatalogues
    : existsSync(join(frontendSrcDir, 'i18n', 'translations.ts'))
      ? parseFrontendTranslations(
          readFileSync(join(frontendSrcDir, 'i18n', 'translations.ts'), 'utf8'),
        )
      : {};
  const ui = auditUiCopy({
    frontendSrcDir,
    frontendCatalogues: auditRealUi ? frontendCatalogues : catalogues,
    keyUniverse: new Set([
      ...Object.keys(catalogues[REFERENCE_LOCALE] ?? {}),
      ...Object.keys(auditDictionary[REFERENCE_LOCALE] ?? {}),
    ]),
  });
  issues.push(...ui.issues);
  usedKeyCount = ui.usedKeys.size;
}

if (jsonOutput) {
  console.log(
    JSON.stringify(
      {
        ok: issues.length === 0,
        keyCount: catalogueResult.refKeys.size,
        usedKeyCount,
        locales: SUPPORTED_LOCALES,
        frontendSrc: relative(repoRoot, frontendSrcDir),
        issues,
      },
      null,
      2,
    ),
  );
} else if (issues.length === 0) {
  console.log(
    `check-i18n: OK — ${catalogueResult.refKeys.size} keys complete and verified across ${SUPPORTED_LOCALES.join(', ')}` +
      (skipUiAudit
        ? '.'
        : `, UI copy audited against ${usedKeyCount} keys rendered by the screens.`),
  );
} else {
  console.error(`check-i18n: FAILED — ${issues.length} issue(s) found:`);
  for (const issue of issues) {
    const where = issue.file ? ` ${issue.file}:${issue.line}` : '';
    console.error(`  [${issue.kind}] (${issue.locale})${where} ${issue.message}`);
  }
}

process.exit(issues.length === 0 ? 0 : 1);
