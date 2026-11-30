/**
 * `useApiErrorCopy` — the single path every screen uses to turn a failure into
 * localized copy (SPEC §8.2). Three cases, and they are the only three the
 * `i18n-audit` allows:
 *
 * - a failure the client generated itself (`translationKey` set) → catalogue copy;
 * - a `detail` the backend sent → verbatim data, never translated;
 * - anything else → the caller's catalogue fallback.
 */
import type { ReactNode } from 'react';
import { renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useApiErrorCopy } from '../api/error-copy';
import { ApiError } from '../api/client';
import { UiPreferencesProvider, useUiPreferences } from '../i18n/context';
import { TRANSLATIONS } from '../i18n/translations';

describe('useApiErrorCopy', () => {
  it('translates a client-generated failure through the active catalogue', () => {
    const { result } = renderHook(() => useApiErrorCopy());
    const error = new ApiError(0, 'Network request failed', 'errorNetwork');

    // The isolated hook reads the documented fallback locale (`en`).
    expect(result.current(error, 'errorLoadAgents')).toBe(TRANSLATIONS.en.errorNetwork);
    expect(result.current(error, 'errorLoadAgents')).not.toContain('Network request failed');
  });

  it('shows a backend detail verbatim because it is data, not UI copy', () => {
    const { result } = renderHook(() => useApiErrorCopy());
    const detail = 'goal must be at least 24 characters';

    expect(result.current(new ApiError(422, detail), 'errorCreateAgent')).toBe(detail);
  });

  it('falls back to the caller key for any other throw', () => {
    const { result } = renderHook(() => useApiErrorCopy());

    expect(result.current(new TypeError('boom'), 'errorLoadRuns')).toBe(
      TRANSLATIONS.en.errorLoadRuns,
    );
    expect(result.current(undefined, 'errorResumeRun')).toBe(TRANSLATIONS.en.errorResumeRun);
  });

  it('renders the language the user is actually reading', () => {
    // Under the real provider — not the isolated-test fallback — the same failure
    // has to speak Arabic, which is what makes an error surface "translated".
    localStorage.setItem('i18nextLng', 'ar');
    try {
      const { result } = renderHook(
        () => ({ locale: useUiPreferences().locale, copy: useApiErrorCopy() }),
        { wrapper: ProviderWrapper },
      );
      expect(result.current.locale).toBe('ar');
      expect(result.current.copy(new TypeError('boom'), 'errorLoadRuns')).toBe(
        TRANSLATIONS.ar.errorLoadRuns,
      );
      expect(result.current.copy(new ApiError(0, 'Network request failed', 'errorNetwork'), 'errorLoadRuns')).toBe(
        TRANSLATIONS.ar.errorNetwork,
      );
    } finally {
      localStorage.removeItem('i18nextLng');
    }
  });
});

function ProviderWrapper({ children }: { children: ReactNode }) {
  return <UiPreferencesProvider>{children}</UiPreferencesProvider>;
}
