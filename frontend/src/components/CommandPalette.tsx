import { useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useUiPreferences } from '../i18n/context';

interface CommandPaletteProps {
  /** Called when the palette should close (Escape, backdrop action, or navigation). */
  onClose: () => void;
}

/**
 * Command palette dialog (SPEC §8.3 J, §8.2 accessibility).
 *
 * Accessibility contract enforced by `src/__tests__/accessibility.test.tsx`:
 * - `role="dialog"` + `aria-modal="true"` + `aria-labelledby` pointing at the
 *   visible heading, so the dialog always has an accessible name (axe
 *   `aria-dialog-name`).
 * - The panel is programmatically focused on mount and is focusable
 *   (`tabIndex={-1}`) so keyboard users land inside the dialog.
 * - Tab wraps inside the panel (focus trap) and Escape closes it; the App shell
 *   owns the window-level key handler and restores focus to the trigger.
 */
export function CommandPalette({ onClose }: CommandPaletteProps) {
  const { t } = useUiPreferences();
  const navigate = useNavigate();
  const panelRef = useRef<HTMLDivElement | null>(null);
  const titleId = 'command-palette-title';

  useEffect(() => {
    panelRef.current?.focus();
  }, []);

  // Focus trap: `aria-modal="true"` promises that Tab cannot leave the dialog,
  // so wrap focus at both ends of the panel's focusable content.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Tab') return;
      const panel = panelRef.current;
      if (!panel) return;
      const focusable = Array.from(
        panel.querySelectorAll<HTMLElement>('button, [href], [tabindex]:not([tabindex="-1"])'),
      );
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, []);

  const go = (path: string) => {
    onClose();
    navigate(path);
  };

  return (
    <div className="modal-backdrop">
      <div
        ref={panelRef}
        className="modal-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        data-testid="command-palette-dialog"
      >
        <h2 id={titleId}>{t('commandPalette')}</h2>
        <button type="button" className="btn-secondary" onClick={() => go('/chat')}>
          {t('navChat')}
        </button>
        <button type="button" className="btn-secondary" onClick={() => go('/agents')}>
          {t('navAgents')}
        </button>
        <button type="button" className="btn-secondary" onClick={() => go('/connections')}>
          {t('navConnections')}
        </button>
        <button type="button" onClick={onClose} data-testid="close-palette-button">
          {t('closePalette')}
        </button>
      </div>
    </div>
  );
}

export default CommandPalette;
