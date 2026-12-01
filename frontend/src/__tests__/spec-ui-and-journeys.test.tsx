import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { TRANSLATIONS } from '../i18n/translations';

const here = dirname(fileURLToPath(import.meta.url));
const srcRoot = join(here, '..');

function walkFiles(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) {
      out.push(...walkFiles(full));
    } else if (/\.(ts|tsx|css)$/.test(name)) {
      out.push(full);
    }
  }
  return out;
}

describe('SPEC §8 i18n, RTL, design tokens, and frontend safety rules', () => {
  it('ar, en, and fa locales define identical non-empty translation keys', () => {
    const arKeys = Object.keys(TRANSLATIONS.ar).sort();
    const enKeys = Object.keys(TRANSLATIONS.en).sort();
    const faKeys = Object.keys(TRANSLATIONS.fa).sort();

    expect(arKeys).toEqual(enKeys);
    expect(faKeys).toEqual(enKeys);

    for (const locale of ['ar', 'en', 'fa'] as const) {
      for (const [key, val] of Object.entries(TRANSLATIONS[locale])) {
        expect(val.trim().length, `${locale}.${key} must be non-empty`).toBeGreaterThan(0);
      }
    }
  });

  it('enforces logical-only CSS, design tokens, no localhost, and no dangerouslySetInnerHTML', () => {
    const violations: string[] = [];

    for (const full of walkFiles(srcRoot)) {
      const rel = relative(srcRoot, full);
      if (rel.endsWith('.test.ts') || rel.endsWith('.test.tsx') || rel.startsWith('test/')) {
        continue;
      }
      const content = readFileSync(full, 'utf8');

      if (/\b(?:ml|mr|pl|pr|text-left|text-right)-/.test(content)) {
        violations.push(`${rel}: physical Tailwind direction class`);
      }
      if (/\b(?:bg-slate|text-slate|bg-zinc|bg-gray)-\d+/.test(content)) {
        violations.push(`${rel}: hardcoded palette class`);
      }
      if (/\b(?:localhost|127\.0\.0\.1)\b/.test(content)) {
        violations.push(`${rel}: hardcoded loopback host`);
      }
      if (content.includes('dangerouslySetInnerHTML')) {
        violations.push(`${rel}: unsanitized dangerouslySetInnerHTML`);
      }
      if (rel.endsWith('.tsx') && /#[0-9a-fA-F]{3,8}\b/.test(content)) {
        violations.push(`${rel}: raw hex color in component`);
      }
    }

    expect(violations).toEqual([]);
  });
});

describe('Integrated UI journeys across App shell', () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    localStorage.clear();
    fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  function jsonResp(body: unknown, status = 200) {
    return {
      ok: status >= 200 && status < 300,
      status,
      text: async () => (body === undefined ? '' : JSON.stringify(body)),
    };
  }

  it('renders First-Run setup when uninitialized, creates owner, switches RTL/LTR & theme, and opens Command Palette', async () => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url === '/api/auth/status') return jsonResp({ initialized: false });
      if (url === '/api/auth/setup' && init?.method === 'POST') {
        return jsonResp(
          {
            token: 'tok_owner',
            user: {
              id: 'u1',
              email: 'owner@example.com',
              role: 'owner',
              organization_id: 'org1',
            },
          },
          201,
        );
      }
      if (url === '/api/agents') return jsonResp([]);
      if (url === '/api/runs') return jsonResp([]);
      if (url === '/api/approvals') return jsonResp([]);
      if (url === '/api/connections/browser/devices') return jsonResp([]);
      return jsonResp({});
    });

    render(
      <MemoryRouter initialEntries={['/']}>
        <App />
      </MemoryRouter>,
    );

    expect(await screen.findByTestId('first-run-heading')).toBeInTheDocument();
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');

    await userEvent.type(screen.getByTestId('email-input'), 'owner@example.com');
    // Generated so the test file never carries a credential-like literal.
    const formPassword = `pw-${Math.random().toString(36).slice(2)}${Math.random().toString(36).slice(2)}`;
    await userEvent.type(screen.getByTestId('password-input'), formPassword);
    await userEvent.type(screen.getByTestId('confirm-password-input'), formPassword);
    await userEvent.click(screen.getByTestId('create-account-button'));

    expect(await screen.findByTestId('command-center-heading')).toBeInTheDocument();

    // Switch language to English (LTR) and Persian (RTL)
    await userEvent.click(screen.getByTestId('language-switch'));
    await userEvent.click(screen.getByTestId('lang-en'));
    expect(document.documentElement.getAttribute('dir')).toBe('ltr');

    await userEvent.click(screen.getByTestId('language-switch'));
    await userEvent.click(screen.getByTestId('lang-fa'));
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');

    // Toggle theme dark <-> light
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark');
    await userEvent.click(screen.getByTestId('theme-toggle'));
    expect(document.documentElement.getAttribute('data-theme')).toBe('light');

    // Command palette Ctrl+K & Escape
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    expect(screen.getByTestId('command-palette-dialog')).toBeInTheDocument();
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => {
      expect(screen.queryByTestId('command-palette-dialog')).not.toBeInTheDocument();
    });
  });

  it('pairs a browser device, resumes a waiting_for_user run in Live Browser, and approves in Inbox', async () => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url === '/api/auth/status') return jsonResp({ initialized: true });
      if (url === '/api/auth/me') {
        return jsonResp({
          id: 'u1',
          email: 'owner@example.com',
          role: 'owner',
          organization_id: 'org1',
        });
      }
      if (url === '/api/system/emergency-stop') return jsonResp({ engaged: false, reason: null });
      if (url === '/api/connections/browser/devices') return jsonResp([]);
      if (url === '/api/connections/browser/pair/start') {
        return jsonResp({ code: 'ABCD1234', expires_in: 300 });
      }
      if (url === '/api/connections/browser/pair/complete') {
        return jsonResp(
          {
            id: 'dev_1',
            name: 'Browser Device',
            userscript_version: '1.0.0',
            state: 'READY',
            revoked: false,
            last_seen_at: '2026-11-28T00:00:00Z',
            created_at: '2026-11-28T00:00:00Z',
          },
          201,
        );
      }
      if (url === '/api/runs') {
        return jsonResp([
          {
            id: 'run_wait_1',
            agent_id: 'agent_1',
            status: 'waiting_for_user',
            created_at: '2026-11-28T00:00:00Z',
          },
        ]);
      }
      if (url === '/api/runs/run_wait_1/resume' && init?.method === 'POST') {
        return jsonResp({
          id: 'run_wait_1',
          agent_id: 'agent_1',
          status: 'completed',
          created_at: '2026-11-28T00:00:00Z',
        });
      }
      if (url === '/api/runs/run_wait_1/events') {
        return jsonResp([
          {
            event_id: 'evt_1',
            run_id: 'run_wait_1',
            sequence: 1,
            event_type: 'run.started',
            payload: {},
            created_at: '2026-11-28T00:00:00Z',
          },
          {
            event_id: 'evt_2',
            run_id: 'run_wait_1',
            sequence: 2,
            event_type: 'browser.resumed',
            payload: {},
            created_at: '2026-11-28T00:00:01Z',
          },
        ]);
      }
      if (url === '/api/approvals') {
        return jsonResp([
          {
            id: 'apr_1',
            run_id: 'run_1',
            agent_id: 'agent_1',
            tool_name: 'workspace_note',
            action_type: 'tool_call',
            arguments: { note: 'ok' },
            status: 'pending',
            created_at: '2026-11-28T00:00:00Z',
          },
        ]);
      }
      if (url === '/api/approvals/apr_1/decide' && init?.method === 'POST') {
        return jsonResp({
          id: 'apr_1',
          run_id: 'run_1',
          agent_id: 'agent_1',
          tool_name: 'workspace_note',
          action_type: 'tool_call',
          arguments: { note: 'ok' },
          status: 'approved',
          created_at: '2026-11-28T00:00:00Z',
        });
      }
      return jsonResp([]);
    });

    render(
      <MemoryRouter initialEntries={['/connections']}>
        <App />
      </MemoryRouter>,
    );

    expect(await screen.findByTestId('connections-heading')).toBeInTheDocument();
    await userEvent.click(screen.getByTestId('start-pairing-button'));
    expect(await screen.findByTestId('pairing-code-display')).toHaveTextContent('ABCD1234');
    // The display element carries the localized label next to the code, so the
    // code itself is addressable on its own: a journey (or a screen reader)
    // must be able to read it without the label text around it.
    expect(await screen.findByTestId('pairing-code-value')).toHaveTextContent('ABCD1234');
    expect(screen.getByTestId('pairing-code-value').textContent?.trim()).toBe('ABCD1234');
    await userEvent.type(screen.getByTestId('pairing-code-input'), 'ABCD1234');
    await userEvent.click(screen.getByTestId('save-connection-button'));
    expect(await screen.findByTestId('device-row')).toHaveTextContent(/READY/);

    // Navigate to Runs -> Live Browser Takeover -> Resume
    await userEvent.click(screen.getByTestId('nav-runs-nav'));
    expect(await screen.findByTestId('runs-heading')).toBeInTheDocument();
    await userEvent.click(await screen.findByTestId('open-live-browser-button'));
    // The journey renders in the default Arabic locale, so the banner has to carry
    // the Arabic copy. Asserting the English phrase here would only stay green
    // while the AR catalogue leaked English into it — which it no longer does.
    expect(screen.getByTestId('waiting-for-user-banner')).toHaveTextContent(
      TRANSLATIONS.ar.waitingForUserBanner,
    );
    await userEvent.click(screen.getByTestId('resume-button'));
    expect(await screen.findByTestId('resumed-indicator')).toBeInTheDocument();

    // Navigate to Approvals -> Approve pending tool call
    await userEvent.click(screen.getByTestId('nav-approvals-nav'));
    expect(await screen.findByTestId('approvals-heading')).toBeInTheDocument();
    await userEvent.click(await screen.findByTestId('approve-approval-button'));
    expect(await screen.findByTestId('approval-toast')).toBeInTheDocument();
  });
});
