/**
 * Tri-locale internationalisation entry point (`ar`, `en`, `fa`) for NEXUS AGENT OS.
 *
 * Provides complete Arabic (default RTL), English (LTR), and Persian (RTL)
 * translation catalogues, active-language `<html lang/dir>` synchronization,
 * and compile-time + runtime missing-key detection.
 */

import ar from './locales/ar.json';
import en from './locales/en.json';
import fa from './locales/fa.json';
import {
  DEFAULT_LOCALE,
  LOCALE_DIRECTION,
  LOCALE_NATIVE_NAME,
  LOCALE_STORAGE_KEY,
  SUPPORTED_LOCALES,
  applyDocumentLanguage,
  documentLanguageAttributes,
  isSupportedLocale,
  resolveActiveLocale,
  resolveDirection,
  type HtmlLanguageAttributes,
  type SupportedLocale,
  type TextDirection,
} from './direction';
import {
  TranslationCoverageError,
  assertCompleteCatalogues,
  extractPlaceholders,
  validateCatalogues,
  type CoverageIssue,
  type CoverageIssueKind,
  type CoverageReport,
  type ValidateCataloguesOptions,
} from './coverage';

export type TranslationKey = keyof typeof en;
export type TranslationDictionary = Readonly<Record<TranslationKey, string>>;

export const CATALOGUES: Readonly<Record<SupportedLocale, TranslationDictionary>> = {
  ar: ar satisfies TranslationDictionary,
  en: en satisfies TranslationDictionary,
  fa: fa satisfies TranslationDictionary,
};

export interface TranslatorOptions {
  catalogues?: Readonly<Record<SupportedLocale, Record<string, string>>>;
  fallbackLocale?: SupportedLocale;
  /**
   * Defaults to `Boolean(import.meta.env?.DEV)`: throws in development/tests so
   * missing keys fail fast, and logs + degrades gracefully in production builds.
   */
  throwOnMissingKey?: boolean;
  onMissingKey?: (message: string, key: string, activeLocale: SupportedLocale) => void;
}

export function createTranslator(
  activeLocale: SupportedLocale = DEFAULT_LOCALE,
  options: TranslatorOptions = {},
): (key: TranslationKey | (string & {}), params?: Readonly<Record<string, string | number>>) => string {
  const catalogues = options.catalogues ?? CATALOGUES;
  const fallbackLocale = options.fallbackLocale ?? DEFAULT_LOCALE;
  const defaultThrow =
    typeof import.meta !== 'undefined' && Boolean(import.meta.env?.DEV);
  const throwOnMissingKey = options.throwOnMissingKey ?? defaultThrow;

  return (key, params) => {
    const activeDict: Readonly<Record<string, string>> = catalogues[activeLocale] ?? {};
    const fallbackDict: Readonly<Record<string, string>> = catalogues[fallbackLocale] ?? {};
    const hasInActive =
      Object.prototype.hasOwnProperty.call(activeDict, key) &&
      typeof activeDict[key] === 'string' &&
      activeDict[key].trim().length > 0;

    if (!hasInActive) {
      const missingInLocales: SupportedLocale[] = [activeLocale];
      const hasInFallback =
        fallbackLocale !== activeLocale &&
        Object.prototype.hasOwnProperty.call(fallbackDict, key) &&
        typeof fallbackDict[key] === 'string' &&
        fallbackDict[key].trim().length > 0;
      if (fallbackLocale !== activeLocale && !hasInFallback) {
        missingInLocales.push(fallbackLocale);
      }

      const message = `[i18n] missing translation key "${key}" in ${missingInLocales.join(', ')} (active language: "${activeLocale}")`;
      if (throwOnMissingKey) {
        throw new Error(message);
      }
      if (options.onMissingKey) {
        options.onMissingKey(message, key, activeLocale);
      } else {
        console.error(message);
      }
      const fallbackTemplate = hasInFallback ? fallbackDict[key] : key;
      return interpolate(fallbackTemplate, params);
    }

    return interpolate(activeDict[key], params);
  };
}

function interpolate(
  template: string,
  params?: Readonly<Record<string, string | number>>,
): string {
  if (!params) return template;
  return template
    .replace(/\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}/g, (match, token: string) =>
      Object.prototype.hasOwnProperty.call(params, token) ? String(params[token]) : match,
    )
    .replace(/(?<!\{)\{\s*([A-Za-z0-9_.-]+)\s*\}(?!\})/g, (match, token: string) =>
      Object.prototype.hasOwnProperty.call(params, token) ? String(params[token]) : match,
    );
}

export {
  ar,
  en,
  fa,
  DEFAULT_LOCALE,
  LOCALE_DIRECTION,
  LOCALE_NATIVE_NAME,
  LOCALE_STORAGE_KEY,
  SUPPORTED_LOCALES,
  TranslationCoverageError,
  applyDocumentLanguage,
  assertCompleteCatalogues,
  documentLanguageAttributes,
  extractPlaceholders,
  isSupportedLocale,
  resolveActiveLocale,
  resolveDirection,
  validateCatalogues,
  type CoverageIssue,
  type CoverageIssueKind,
  type CoverageReport,
  type HtmlLanguageAttributes,
  type SupportedLocale,
  type TextDirection,
  type ValidateCataloguesOptions,
};
