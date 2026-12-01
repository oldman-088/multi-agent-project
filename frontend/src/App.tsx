import { useCallback, useEffect, useRef, useState } from 'react';
import { NavLink, Route, Routes } from 'react-router-dom';
import { apiClient, type AuthUser } from './api/client';
import { CommandPalette } from './components/CommandPalette';
import { UiPreferencesProvider, useUiPreferences } from './i18n/context';
import type { Locale } from './i18n/translations';
import { AgentsPage } from './pages/Agents';
import { ApprovalsPage } from './pages/Approvals';
import { ChatPage } from './pages/Chat';
import { CommandCenter } from './pages/CommandCenter';
import { ConnectionsPage } from './pages/Connections';
import { FirstRunPage } from './pages/FirstRun';
import { RunsPage } from './pages/Runs';

/**
 * Language menu (SPEC §8.2).
 *
 * The names are ISO 639 *endonyms*: each language is written in its own script on
 * purpose, so a Persian reader finds the Persian entry even while the interface
 * is still Arabic. This is the one part of the header that must NOT go through
 * `t()` — translating an endonym makes it unfindable — and `scripts/check-i18n.mjs`
 * allows these three literals while still failing any other hard-coded copy.
 */
const LOCALE_OPTIONS: ReadonlyArray<{ code: Locale; name: string }> = [
  { code: 'ar', name: 'العربية' },
  { code: 'en', name: 'English' },
  { code: 'fa', name: 'فارسی' },
];

function AppShellInner() {
  const { locale, setLocale, theme, toggleTheme, t } = useUiPreferences();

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

  // Focus is returned to the element that opened the palette however it closes
  // (Escape, Ctrl/⌘+K, the Close button, or navigating from the palette), so
  // keyboard operation never drops the user at the top of the document.
  const paletteTriggerRef = useRef<HTMLButtonElement | null>(null);
  const paletteWasOpen = useRef(false);

  useEffect(() => {
    if (paletteWasOpen.current && !paletteOpen) {
      paletteTriggerRef.current?.focus();
    }
    paletteWasOpen.current = paletteOpen;
  }, [paletteOpen]);

  const closePalette = useCallback(() => {
    setPaletteOpen(false);
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen((prev) => !prev);
      } else if (event.altKey && event.key.toLowerCase() === 't') {
        // Alt+T toggles the theme — documented in the Keyboard Shortcuts panel.
        event.preventDefault();
        toggleTheme();
      } else if (event.key === 'Escape') {
        setPaletteOpen(false);
        setLangMenuOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [toggleTheme]);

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
      <CommandCenter authenticated={Boolean(user)} />
    );

  return (
    <div data-testid="app-shell" className="app-shell">
      <a href="#main-content" className="skip-link">
        {t('skipToContent')}
      </a>

      <header className="app-header">
        <nav className="app-nav" aria-label={t('mainNavigation')}>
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
            ref={paletteTriggerRef}
            type="button"
            className="btn-secondary"
            data-testid="command-palette-trigger"
            aria-haspopup="dialog"
            aria-keyshortcuts="Control+K Meta+K"
            onClick={() => setPaletteOpen(true)}
          >
            {t('commandPalette')} (Ctrl+K)
          </button>

          <button
            type="button"
            className="btn-secondary"
            data-testid="theme-toggle"
            aria-keyshortcuts="Alt+T"
            onClick={toggleTheme}
          >
            {theme === 'dark' ? t('themeLight') : t('themeDark')}
          </button>

          <button
            type="button"
            className="btn-secondary"
            data-testid="language-switch"
            aria-haspopup="menu"
            aria-expanded={langMenuOpen}
            aria-label={t('languageLabel')}
            onClick={() => setLangMenuOpen((prev) => !prev)}
          >
            {LOCALE_OPTIONS.find((option) => option.code === locale)?.name ?? locale}
          </button>

          {langMenuOpen && (
            <div role="menu" className="header-controls" aria-label={t('languageLabel')}>
              {LOCALE_OPTIONS.map((option) => (
                <button
                  key={option.code}
                  type="button"
                  role="menuitem"
                  className="btn-secondary"
                  data-testid={`lang-${option.code}`}
                  aria-current={option.code === locale ? 'true' : undefined}
                  onClick={() => {
                    setLocale(option.code);
                    setLangMenuOpen(false);
                  }}
                >
                  {option.name}
                </button>
              ))}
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

      {paletteOpen && <CommandPalette onClose={closePalette} />}

      <main id="main-content">
        <Routes>
          <Route path="/" element={homeElement} />
          <Route path="/dashboard" element={<CommandCenter authenticated={Boolean(user)} />} />
          <Route path="/command-center" element={<CommandCenter authenticated={Boolean(user)} />} />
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
