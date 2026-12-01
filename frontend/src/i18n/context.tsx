import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import {
  LOCALE_DIR,
  TRANSLATIONS,
  type Direction,
  type Locale,
  type ThemeMode,
  type TranslationKey,
} from './translations';

interface UiPreferencesContextValue {
  locale: Locale;
  dir: Direction;
  theme: ThemeMode;
  setLocale: (next: Locale) => void;
  toggleTheme: () => void;
  t: (key: TranslationKey) => string;
}

function readInitialLocale(): Locale {
  try {
    const raw = localStorage.getItem('i18nextLng');
    if (raw === 'ar' || raw === 'en' || raw === 'fa') {
      return raw;
    }
  } catch {
    // storage unavailable
  }
  return 'ar';
}

function readInitialTheme(): ThemeMode {
  try {
    const raw = localStorage.getItem('nexusTheme');
    if (raw === 'light' || raw === 'dark') {
      return raw;
    }
  } catch {
    // storage unavailable
  }
  return 'dark';
}

const UiPreferencesContext = createContext<UiPreferencesContextValue | null>(null);

export function UiPreferencesProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(readInitialLocale);
  const [theme, setThemeState] = useState<ThemeMode>(readInitialTheme);

  const dir = LOCALE_DIR[locale];

  useEffect(() => {
    document.documentElement.setAttribute('lang', locale);
    document.documentElement.setAttribute('dir', dir);
    try {
      localStorage.setItem('i18nextLng', locale);
    } catch {
      // ignore storage errors
    }
  }, [locale, dir]);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    try {
      localStorage.setItem('nexusTheme', theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  const setLocale = useCallback((next: Locale) => {
    setLocaleState(next);
  }, []);

  const toggleTheme = useCallback(() => {
    setThemeState((prev) => (prev === 'dark' ? 'light' : 'dark'));
  }, []);

  const t = useCallback(
    (key: TranslationKey): string => TRANSLATIONS[locale][key],
    [locale],
  );

  const value = useMemo(
    () => ({ locale, dir, theme, setLocale, toggleTheme, t }),
    [locale, dir, theme, setLocale, toggleTheme, t],
  );

  return (
    <UiPreferencesContext.Provider value={value}>
      {children}
    </UiPreferencesContext.Provider>
  );
}

/**
 * Fallback for components rendered outside the App shell (isolated unit tests).
 *
 * It is a module-level constant, not an object literal inside the hook: a fresh
 * `t` on every render would change the identity of every `useCallback`/`useEffect`
 * that depends on it, which re-triggers page loads in a loop. Keeping the
 * fallback stable is what makes `useApiErrorCopy` (and therefore every error
 * banner) safe to compose into those callbacks.
 */
const FALLBACK_UI_PREFERENCES: UiPreferencesContextValue = {
  locale: 'en',
  dir: 'ltr',
  theme: 'dark',
  setLocale: () => undefined,
  toggleTheme: () => undefined,
  t: (key: TranslationKey) => TRANSLATIONS.en[key],
};

export function useUiPreferences(): UiPreferencesContextValue {
  return useContext(UiPreferencesContext) ?? FALLBACK_UI_PREFERENCES;
}
