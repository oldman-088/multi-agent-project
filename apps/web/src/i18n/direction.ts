/**
 * Active-language direction and `<html lang>` / `<html dir>` synchronization
 * (SPEC §8.2: Arabic default RTL, Persian RTL, English LTR).
 */

export const SUPPORTED_LOCALES = ['ar', 'en', 'fa'] as const;
export type SupportedLocale = (typeof SUPPORTED_LOCALES)[number];
export type TextDirection = 'rtl' | 'ltr';

export const DEFAULT_LOCALE: SupportedLocale = 'ar';
export const LOCALE_STORAGE_KEY = 'i18nextLng';

export const LOCALE_DIRECTION: Readonly<Record<SupportedLocale, TextDirection>> = {
  ar: 'rtl',
  en: 'ltr',
  fa: 'rtl',
};

export const LOCALE_NATIVE_NAME: Readonly<Record<SupportedLocale, string>> = {
  ar: 'العربية',
  en: 'English',
  fa: 'فارسی',
};

export interface HtmlLanguageAttributes {
  lang: SupportedLocale;
  dir: TextDirection;
}

export function isSupportedLocale(value: unknown): value is SupportedLocale {
  return value === 'ar' || value === 'en' || value === 'fa';
}

export function resolveDirection(locale: SupportedLocale): TextDirection {
  return LOCALE_DIRECTION[locale];
}

export function documentLanguageAttributes(locale: SupportedLocale): HtmlLanguageAttributes {
  return {
    lang: locale,
    dir: resolveDirection(locale),
  };
}

export function resolveActiveLocale(
  storage?: Pick<Storage, 'getItem'> | null,
  fallback: SupportedLocale = DEFAULT_LOCALE,
): SupportedLocale {
  const store =
    storage !== undefined
      ? storage
      : typeof window !== 'undefined'
        ? window.localStorage
        : null;
  if (store) {
    try {
      const stored = store.getItem(LOCALE_STORAGE_KEY);
      if (isSupportedLocale(stored)) {
        return stored;
      }
    } catch {
      // Storage unavailable (private context / restricted iframe); use fallback.
    }
  }
  return fallback;
}

/**
 * Sets `lang` and `dir` on the document's root `<html>` element from the active
 * locale and returns the applied attributes.
 */
export function applyDocumentLanguage(
  locale: SupportedLocale,
  doc: Pick<Document, 'documentElement'> | null = typeof document !== 'undefined'
    ? document
    : null,
): HtmlLanguageAttributes {
  const attrs = documentLanguageAttributes(locale);
  if (doc?.documentElement) {
    doc.documentElement.setAttribute('lang', attrs.lang);
    doc.documentElement.setAttribute('dir', attrs.dir);
  }
  return attrs;
}
