import { useCallback } from 'react';
import { useUiPreferences } from '../i18n/context';
import type { TranslationKey } from '../i18n/translations';
import { ApiError } from './client';

/**
 * Turns a thrown failure into copy the user can read in the active language
 * (SPEC §8.2 — tri-locale parity must cover error surfaces, not only labels).
 *
 * Two kinds of message reach the UI and only one of them is UI copy:
 *
 * - a message the client itself generated (`ApiError.translationKey` is set):
 *   interface text, looked up in the catalogue of the active locale and rendered
 *   translated;
 * - the `detail` the backend sent with a non-2xx response: *data*, echoing
 *   whatever the API produced, so it is shown verbatim like a run event payload
 *   or an agent name and never run through `t()`.
 *
 * `fallbackKey` is required, so a page cannot render an error banner with a
 * hard-coded English string: the compiler forces every call site to name a
 * catalogue key, and `scripts/check-i18n.mjs` fails if that key is missing in
 * `ar`, `en` or `fa`.
 */
export function useApiErrorCopy(): (error: unknown, fallbackKey: TranslationKey) => string {
  const { t } = useUiPreferences();

  return useCallback(
    (error: unknown, fallbackKey: TranslationKey): string => {
      if (error instanceof ApiError) {
        if (error.translationKey) {
          return t(error.translationKey);
        }
        return error.message;
      }
      return t(fallbackKey);
    },
    [t],
  );
}
