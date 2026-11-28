import { useCallback, useEffect, useState } from 'react';
import { Link, NavLink, Route, Routes, useNavigate } from 'react-router-dom';
import { apiClient, type AuthUser } from './api/client';
import { UiPreferencesProvider, useUiPreferences } from './i18n/context';
import { AgentsPage } from './pages/Agents';
import { ApprovalsPage } from './pages/Approvals';
import { ChatPage } from './pages/Chat';
import { ConnectionsPage } from './pages/Connections';
import { FirstRunPage } from './pages/FirstRun';
import { RunsPage } from './pages/Runs';

interface KpiCounts {
  agents: number;
  runs: number;
  pendingApprovals: number;
  pairedDevices: number;
}

function Dashboard({ authenticated }: { authenticated: boolean }) {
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

      <nav className="app-nav">
        <Link to="/chat" data-testid="nav-chat">
          {t('navChat')}
        </Link>
        <Link to="/agents" data-testid="nav-agents">
          {t('navAgents')}
        </Link>
        <Link to="/connections" data-testid="nav-connections">
          {t('navConnections')}
        </Link>
        <Link to="/runs" data-testid="nav-runs">
          {t('navRuns')}
        </Link>
        <Link to="/approvals" data-testid="nav-approvals">
          {t('navApprovals')}
        </Link>
      </nav>
    </section>
  );
}

function AppShellInner() {
  const { locale, setLocale, theme, toggleTheme, t } = useUiPreferences();
  const navigate = useNavigate();

  const [initialized, setInitialized] = useState<boolean | null>(null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [langMenuOpen, setLangMenuOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [emergencyEngaged, setEmergencyEngaged] = useState(false);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const status = await apiClient.getAuthStatus();
        if (!active) return;
        setInitialized(status.initialized);
        if (status.initialized) {
          try {
            const me = await apiClient.getAuthMe();
            if (!active) return;
            setUser(me);
            const stop = await apiClient.getEmergencyStop();
            if (active) setEmergencyEngaged(stop.engaged);
          } catch {
            if (active) setUser(null);
          }
        }
      } catch {
        // Offline / unit-test fallback: render dashboard shell directly.
        if (active) setInitialized(true);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen((prev) => !prev);
      } else if (event.key === 'Escape') {
        setPaletteOpen(false);
        setLangMenuOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const handleToggleEmergencyStop = useCallback(async () => {
    try {
      if (emergencyEngaged) {
        const res = await apiClient.clearEmergencyStop();
        setEmergencyEngaged(res.engaged);
      } else {
        const res = await apiClient.engageEmergencyStop();
        setEmergencyEngaged(res.engaged);
      }
    } catch {
      // ignore if unauthenticated
    }
  }, [emergencyEngaged]);

  const homeElement =
    initialized === false ? (
      <FirstRunPage
        mode="setup"
        onAuthenticated={(authed) => {
          setInitialized(true);
          setUser(authed);
        }}
      />
    ) : (
      <Dashboard authenticated={Boolean(user)} />
    );

  return (
    <div data-testid="app-shell" className="app-shell">
      <a href="#main-content" className="skip-link">
        {t('skipToContent')}
      </a>

      <header className="app-header">
        <nav className="app-nav">
          <NavLink to="/" data-testid="nav-dashboard">
            {t('navDashboard')}
          </NavLink>
          <NavLink to="/chat" data-testid="nav-chat-nav">
            {t('navChat')}
          </NavLink>
          <NavLink to="/agents" data-testid="nav-agents-nav">
            {t('navAgents')}
          </NavLink>
          <NavLink to="/connections" data-testid="nav-connections-nav">
            {t('navConnections')}
          </NavLink>
          <NavLink to="/runs" data-testid="nav-runs-nav">
            {t('navRuns')}
          </NavLink>
          <NavLink to="/approvals" data-testid="nav-approvals-nav">
            {t('navApprovals')}
          </NavLink>
        </nav>

        <div className="header-controls">
          <button
            type="button"
            className="btn-secondary"
            data-testid="command-palette-trigger"
            onClick={() => setPaletteOpen(true)}
          >
            {t('commandPalette')} (Ctrl+K)
          </button>

          <button
            type="button"
            className="btn-secondary"
            data-testid="theme-toggle"
            onClick={toggleTheme}
          >
            {theme === 'dark' ? t('themeLight') : t('themeDark')}
          </button>

          <button
            type="button"
            className="btn-secondary"
            data-testid="language-switch"
            aria-expanded={langMenuOpen}
            onClick={() => setLangMenuOpen((prev) => !prev)}
          >
            {locale === 'ar' ? 'العربية (Arabic)' : locale === 'fa' ? 'فارسی' : 'English'}
          </button>

          {langMenuOpen && (
            <div role="menu" className="header-controls">
              <button
                type="button"
                role="menuitem"
                className="btn-secondary"
                data-testid="lang-ar"
                onClick={() => {
                  setLocale('ar');
                  setLangMenuOpen(false);
                }}
              >
                العربية
              </button>
              <button
                type="button"
                role="menuitem"
                className="btn-secondary"
                data-testid="lang-en"
                onClick={() => {
                  setLocale('en');
                  setLangMenuOpen(false);
                }}
              >
                English
              </button>
              <button
                type="button"
                role="menuitem"
                className="btn-secondary"
                data-testid="lang-fa"
                onClick={() => {
                  setLocale('fa');
                  setLangMenuOpen(false);
                }}
              >
                فارسی
              </button>
            </div>
          )}

          <button
            type="button"
            className="btn-danger"
            data-testid="emergency-stop-button"
            onClick={() => void handleToggleEmergencyStop()}
          >
            {emergencyEngaged ? t('clearEmergencyStop') : t('emergencyStop')}
          </button>
        </div>
      </header>

      {emergencyEngaged && (
        <div data-testid="emergency-stop-banner" className="banner-danger" role="alert">
          <span>{t('emergencyEngagedBanner')}</span>
        </div>
      )}

      {paletteOpen && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          data-testid="command-palette-dialog"
        >
          <div className="modal-panel">
            <h2>{t('commandPalette')}</h2>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                setPaletteOpen(false);
                navigate('/chat');
              }}
            >
              {t('navChat')}
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                setPaletteOpen(false);
                navigate('/agents');
              }}
            >
              {t('navAgents')}
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                setPaletteOpen(false);
                navigate('/connections');
              }}
            >
              {t('navConnections')}
            </button>
            <button
              type="button"
              onClick={() => setPaletteOpen(false)}
              data-testid="close-palette-button"
            >
              {t('closePalette')}
            </button>
          </div>
        </div>
      )}

      <main id="main-content">
        <Routes>
          <Route path="/" element={homeElement} />
          <Route path="/dashboard" element={<Dashboard authenticated={Boolean(user)} />} />
          <Route path="/command-center" element={<Dashboard authenticated={Boolean(user)} />} />
          <Route
            path="/login"
            element={
              <FirstRunPage
                mode="login"
                onAuthenticated={(authed) => {
                  setInitialized(true);
                  setUser(authed);
                }}
              />
            }
          />
          <Route path="/chat" element={<ChatPage conversationId="default" />} />
          <Route path="/agents" element={<AgentsPage />} />
          <Route path="/connections" element={<ConnectionsPage />} />
          <Route path="/runs" element={<RunsPage />} />
          <Route path="/approvals" element={<ApprovalsPage />} />
          <Route path="*" element={homeElement} />
        </Routes>
      </main>
    </div>
  );
}

export function App() {
  return (
    <UiPreferencesProvider>
      <AppShellInner />
    </UiPreferencesProvider>
  );
}

export default App;
