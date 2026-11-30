/**
 * NEGATIVE CONTROL — deliberately broken i18n screen for `scripts/check-i18n.mjs`.
 *
 * Nothing here is real UI. The file exists so the tri-locale gate can be proven to
 * fail on each rule it claims to enforce; `frontend/src/__tests__/i18n-coverage.test.tsx`
 * runs the gate over this directory and asserts every issue kind below is reported.
 * If a rule ever stops firing, that test goes red instead of the gate going quietly
 * vacuous.
 *
 * Intentional defects:
 *   - `dir="rtl"` hard-coded instead of derived from the active locale;
 *   - a rendered text node ("Saved items") that bypasses `t()`;
 *   - a hard-coded `aria-label` a screen reader would speak in English only;
 *   - a `.ltr-island` without `dir="ltr"`, so a Latin run is not isolated;
 *   - `t('missingInAll')` for a key no catalogue defines;
 *   - an `en` value holding Arabic-script text, an `ar` value holding English, a
 *     key missing from `ar`, a key only present in `fa`, and a key no screen renders.
 */
import { useUiPreferences } from '../../../src/i18n/context';

export function BrokenScreen() {
  const { t } = useUiPreferences();
  return (
    <section dir="rtl">
      <h1>Saved items</h1>
      <button type="button" aria-label="Save now">
        {t('saveButton')}
      </button>
      <span className="ltr-island">READY</span>
      <p>{t('missingInAll')}</p>
    </section>
  );
}
