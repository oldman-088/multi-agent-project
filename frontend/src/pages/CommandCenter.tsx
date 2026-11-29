import { useEffect, useState } from 'react';
import { apiClient } from '../api/client';
import { KeyboardShortcutsPanel } from '../components/KeyboardShortcutsPanel';
import { useUiPreferences } from '../i18n/context';

const SHORTCUTS_HEADING_ID = 'command-center-shortcuts-heading';

interface KpiCounts {
  agents: number;
  runs: number;
  pendingApprovals: number;
  pairedDevices: number;
}

interface CommandCenterProps {
  authenticated: boolean;
}

/**
 * Command Center (SPEC §8.3 H) — KPI cards with real counts only.
 *
 * Accessibility contract enforced by `src/__tests__/accessibility.test.tsx`:
 * - The shortcuts list is labelled by its own visible heading, and the KPI grid
 *   is a plain div, so the page exposes exactly one content region and no
 *   duplicate navigation landmark (axe `landmark-unique`).
 * - Navigation lives in the single global `<nav>` owned by the App shell, so the
 *   page never renders a second identically-named navigation landmark.
 * - The shortcuts reference is the first item of the canvas; keyboard operation
 *   (Ctrl/⌘+K, Alt+T, Escape) is documented in visible text.
 */
export function CommandCenter({ authenticated }: CommandCenterProps) {
  const { t } = useUiPreferences();
  const [counts, setCounts] = useState<KpiCounts>({
    agents: 0,
    runs: 0,
    pendingApprovals: 0,
    pairedDevices: 0,
  });

  useEffect(() => {
    if (!authenticated || typeof apiClient.listAgents !== 'function') return;
    let active = true;
    void (async () => {
      try {
        const [agents, runs, approvals, devices] = await Promise.all([
          apiClient.listAgents(),
          apiClient.listRuns(),
          apiClient.listApprovals(),
          apiClient.listBrowserDevices(),
        ]);
        if (!active) return;
        setCounts({
          agents: agents.length,
          runs: runs.length,
          pendingApprovals: approvals.filter((a) => a.status === 'pending').length,
          pairedDevices: devices.filter((d) => !d.revoked).length,
        });
      } catch {
        // leave default zero counts when unauthenticated
      }
    })();
    return () => {
      active = false;
    };
  }, [authenticated]);

  return (
    <section data-testid="dashboard-page" className="page">
      <h1 data-testid="command-center-heading">{t('commandCenterHeading')}</h1>
      <p>{t('commandCenterSubtitle')}</p>

      <KeyboardShortcutsPanel headingId={SHORTCUTS_HEADING_ID} />

      <div className="kpi-grid">
        <div className="card" data-testid="kpi-agents">
          <span>{t('kpiAgents')}</span>
          <strong>{counts.agents}</strong>
        </div>
        <div className="card" data-testid="kpi-runs">
          <span>{t('kpiRuns')}</span>
          <strong>{counts.runs}</strong>
        </div>
        <div className="card" data-testid="kpi-approvals">
          <span>{t('kpiPendingApprovals')}</span>
          <strong>{counts.pendingApprovals}</strong>
        </div>
        <div className="card" data-testid="kpi-devices">
          <span>{t('kpiPairedDevices')}</span>
          <strong>{counts.pairedDevices}</strong>
        </div>
      </div>
    </section>
  );
}

export default CommandCenter;
