import { useUiPreferences } from '../i18n/context';

interface KeyboardShortcutsPanelProps {
  /** Id applied to the panel heading so the Command Center can be labelled by it. */
  headingId: string;
}

/**
 * Keyboard-shortcuts reference for the Command Center (SPEC §8.2 "full keyboard
 * operation").
 *
 * Accessibility contract: this panel keeps no landmark role of its own, so the
 * Command Center stays a single content region. Its heading text is exposed as
 * the shortcuts list's name through `aria-labelledby`, which means every list on
 * the page is uniquely named (axe `landmark-unique`) without adding a second
 * navigation or region landmark.
 */
export function KeyboardShortcutsPanel({ headingId }: KeyboardShortcutsPanelProps) {
  const { t } = useUiPreferences();

  const shortcuts: Array<{ labelKey: 'shortcutPalette' | 'shortcutTheme' | 'shortcutDismiss'; keys: string }> = [
    { labelKey: 'shortcutPalette', keys: 'Ctrl / ⌘ + K' },
    { labelKey: 'shortcutTheme', keys: 'Alt + T' },
    { labelKey: 'shortcutDismiss', keys: 'Esc' },
  ];

  return (
    <div className="card" data-testid="shortcuts-panel">
      <h2 id={`${headingId}-title`}>{t('shortcutsHeading')}</h2>
      <dl className="shortcuts-list" aria-labelledby={`${headingId}-title`}>
        {shortcuts.map(({ labelKey, keys }) => (
          <div key={labelKey} className="row-item">
            <dt>{t(labelKey)}</dt>
            <dd className="ltr-island" dir="ltr">
              {keys}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export default KeyboardShortcutsPanel;
