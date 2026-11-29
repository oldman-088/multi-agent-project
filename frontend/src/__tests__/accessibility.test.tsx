/**
 * axe/WCAG accessibility suite for every frontend screen (SPEC §8.2, §9).
 *
 * Coverage contract (AATM-2a595187):
 * - Every page of the frontend is rendered through the real `App` shell and
 *   scanned with axe-core in Arabic (default, RTL), English (LTR) and Persian
 *   (RTL): Command Center, First-Run setup, Login, Chat, Agents, Connections,
 *   Runs (incl. the expanded Live Browser panel) and Approvals.
 * - Each page is scanned in its populated state, its empty/list state, and its
 *   error state, plus the global overlays (command palette, language menu).
 * - The gate is "no `critical` or `serious` axe violations" over the WCAG 2.0/
 *   2.1/2.2 A + AA rule sets (`frontend/src/test/axe.ts`).
 * - Because jsdom cannot paint, `color-contrast` is proven deterministically
 *   against the real design tokens in `frontend/src/styles.css` below.
 * - Every journey's traffic goes through `frontend/src/api/client.ts` (only
 *   relative `/api/...` URLs are exercised, per docs/API.md); the mocked
 *   `fetch` records every request so an off-contract call fails the suite.
 */
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe, { type AxeResults } from 'axe-core';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { API_ENDPOINTS } from '../api/client';
import {
  AXE_OPTIONS,
  LOCALES,
  expectNoSeriousViolations,
  type AxeRun,
  type Locale,
} from '../test/axe';

const here = dirname(fileURLToPath(import.meta.url));
const stylesPath = join(here, '..', 'styles.css');

/* ------------------------------------------------------------------ */
/* Network fixture — every response mirrors docs/API.md               */
/* ------------------------------------------------------------------ */

interface Fixture {
  initialized?: boolean;
  emergencyEngaged?: boolean;
  /** When set, every request fails with this HTTP status. */
  failAll?: number;
}

let fetchMock: ReturnType<typeof vi.fn>;
let requestedUrls: string[];

function jsonResp(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => (body === undefined ? '' : JSON.stringify(body)),
  };
}

const OWNER = { id: 'u1', email: 'owner@example.com', role: 'owner', organization_id: 'org1' };

const AGENT = {
  id: 'agent_1',
  name: 'Research Agent',
  goal: 'Research topics end to end.',
  runtime: 'native',
  created_at: '2026-11-28T00:00:00Z',
  updated_at: '2026-11-28T00:00:00Z',
};

const RUN = {
  id: 'run_1',
  agent_id: 'agent_1',
  status: 'waiting_for_user',
  created_at: '2026-11-28T00:00:00Z',
};

const APPROVAL = {
  id: 'apr_1',
  run_id: 'run_1',
  agent_id: 'agent_1',
  tool_name: 'workspace_note',
  action_type: 'tool_call',
  arguments: { note: 'ok' },
  status: 'pending',
  created_at: '2026-11-28T00:00:00Z',
};

const DEVICE = {
  id: 'dev_1',
  name: 'Browser Device',
  userscript_version: '1.0.0',
  state: 'READY',
  revoked: false,
  last_seen_at: '2026-11-28T00:00:00Z',
  created_at: '2026-11-28T00:00:00Z',
};

const MESSAGE = {
  id: 'msg_1',
  conversation_id: 'default',
  role: 'assistant',
  content: 'Hello from the agent.',
  created_at: '2026-11-28T00:00:00Z',
};

const RUN_EVENT = {
  event_id: 'evt_1',
  run_id: 'run_1',
  sequence: 1,
  event_type: 'run.started',
  payload: {},
  created_at: '2026-11-28T00:00:00Z',
};

function respond(url: string, fixture: Fixture) {
  if (fixture.failAll) return jsonResp({ detail: 'boom' }, fixture.failAll);

  switch (url) {
    case '/api/auth/status':
      return jsonResp({ initialized: fixture.initialized !== false });
    case '/api/auth/me':
      return jsonResp(OWNER);
    case '/api/system/emergency-stop':
      return jsonResp({ engaged: fixture.emergencyEngaged === true, reason: null });
    case '/api/agents':
      return jsonResp([AGENT]);
    case '/api/runs':
      return jsonResp([RUN]);
    case '/api/runs/run_1/events':
      return jsonResp([RUN_EVENT]);
    // POST /api/runs/{id}/resume returns the resumed Run (docs/API.md).
    case '/api/runs/run_1/resume':
      return jsonResp({ ...RUN, status: 'running' });
    // POST /api/runs/{id}/cancel returns the cancelled Run (docs/API.md).
    case '/api/runs/run_1/cancel':
      return jsonResp({ ...RUN, status: 'cancelled' });
    case '/api/approvals':
      return jsonResp([APPROVAL]);
    // POST /api/approvals/{id}/decide returns the decided Approval (docs/API.md).
    case '/api/approvals/apr_1/decide':
      return jsonResp({ ...APPROVAL, status: 'approved' });
    case '/api/connections/browser/devices':
      return jsonResp([DEVICE]);
    // POST /api/connections/browser/pair/start returns a one-time code (docs/API.md).
    case '/api/connections/browser/pair/start':
      return jsonResp({ code: 'ABCD1234', expires_in: 300 });
    // POST /api/connections/browser/pair/complete returns the paired device.
    case '/api/connections/browser/pair/complete':
      return jsonResp(DEVICE);
    case '/api/conversations/default/messages':
      return jsonResp([MESSAGE]);
    default:
      return jsonResp([]);
  }
}

beforeEach(() => {
  localStorage.clear();
  requestedUrls = [];
  fetchMock = vi.fn(async (url: string) => {
    requestedUrls.push(url);
    return respond(url, {});
  });
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.documentElement.removeAttribute('dir');
  document.documentElement.removeAttribute('lang');
  document.documentElement.removeAttribute('data-theme');
});

function useFixture(fixture: Fixture) {
  fetchMock.mockImplementation(async (url: string) => {
    requestedUrls.push(url);
    return respond(url, fixture);
  });
}

/**
 * Renders the App shell on `route` in the requested locale and scans the whole
 * document (overlays included) with axe.
 */
async function scan(
  route: string,
  locale: Locale,
  fixture: Fixture = {},
  options: { theme?: 'dark' | 'light'; settleMs?: number; ready?: () => Promise<unknown> } = {},
): Promise<AxeResults> {
  useFixture(fixture);
  localStorage.setItem('i18nextLng', locale);
  localStorage.setItem('nexusTheme', options.theme ?? 'dark');

  render(
    <MemoryRouter initialEntries={[route]}>
      <App />
    </MemoryRouter>,
  );

  expect(await screen.findByTestId('app-shell')).toBeInTheDocument();
  if (options.ready) await options.ready();
  // Let the async page loads settle before the scan.
  await new Promise((resolve) => setTimeout(resolve, options.settleMs ?? 250));

  return axe.run(document.body, AXE_OPTIONS);
}

/* ------------------------------------------------------------------ */
/* The page inventory (SPEC §8.3 screens that exist in this slice)    */
/* ------------------------------------------------------------------ */

interface PageCase {
  id: string;
  route: string;
  /** Test id that proves the expected screen actually rendered. */
  ready: string;
  fixture?: Fixture;
}

const PAGES: PageCase[] = [
  { id: 'command-center', route: '/', ready: 'command-center-heading' },
  { id: 'command-center-emergency-stop', route: '/', ready: 'emergency-stop-banner', fixture: { emergencyEngaged: true } },
  { id: 'first-run-setup', route: '/', ready: 'first-run-heading', fixture: { initialized: false } },
  { id: 'login', route: '/login', ready: 'login-heading' },
  { id: 'chat', route: '/chat', ready: 'chat-heading' },
  { id: 'agents', route: '/agents', ready: 'agents-heading' },
  { id: 'connections', route: '/connections', ready: 'connections-heading' },
  { id: 'runs', route: '/runs', ready: 'runs-heading' },
  { id: 'approvals', route: '/approvals', ready: 'approvals-heading' },
];

describe('axe accessibility: every page in ar, en and fa', () => {
  for (const page of PAGES) {
    for (const locale of LOCALES) {
      it(`${page.id} [${locale}] has no critical or serious axe violations`, async () => {
        const runs: AxeRun[] = [];

        const results = await scan(page.route, locale, page.fixture ?? {}, {
          ready: async () => {
            expect(await screen.findByTestId(page.ready)).toBeInTheDocument();
          },
        });

        // Locale actually applied: ar/fa are RTL, en is LTR (SPEC §8.2).
        expect(document.documentElement.getAttribute('lang')).toBe(locale);
        expect(document.documentElement.getAttribute('dir')).toBe(locale === 'en' ? 'ltr' : 'rtl');

        runs.push({ locale, journey: page.id, results });
        expectNoSeriousViolations(runs);

        // The journey stayed on contract: relative /api paths only, via client.ts.
        expect(requestedUrls.length).toBeGreaterThan(0);
        for (const url of requestedUrls) {
          expect(url.startsWith('/api/'), `off-contract URL ${url}`).toBe(true);
        }
      });
    }
  }
});

describe('axe accessibility: page states (empty, error, light theme)', () => {
  for (const locale of LOCALES) {
    it(`empty lists on every page [${locale}] have no critical or serious violations`, { timeout: 60_000 }, async () => {
      const runs: AxeRun[] = [];
      useFixture({});
      fetchMock.mockImplementation(async (url: string) => {
        requestedUrls.push(url);
        if (url === '/api/auth/status') return jsonResp({ initialized: true });
        if (url === '/api/auth/me') return jsonResp(OWNER);
        if (url === '/api/system/emergency-stop') return jsonResp({ engaged: false, reason: null });
        return jsonResp([]);
      });

      for (const route of ['/', '/agents', '/connections', '/runs', '/approvals', '/chat']) {
        localStorage.setItem('i18nextLng', locale);
        const { unmount } = render(
          <MemoryRouter initialEntries={[route]}>
            <App />
          </MemoryRouter>,
        );
        expect(await screen.findByTestId('app-shell')).toBeInTheDocument();
        await new Promise((resolve) => setTimeout(resolve, 250));
        runs.push({ locale, journey: `empty ${route}`, results: await axe.run(document.body, AXE_OPTIONS) });
        unmount();
      }

      expectNoSeriousViolations(runs);
    });

    it(`error states on every page [${locale}] have no critical or serious violations`, { timeout: 60_000 }, async () => {
      const runs: AxeRun[] = [];
      useFixture({ failAll: 500 });

      for (const route of ['/agents', '/connections', '/runs', '/approvals', '/chat']) {
        localStorage.setItem('i18nextLng', locale);
        const { unmount } = render(
          <MemoryRouter initialEntries={[route]}>
            <App />
          </MemoryRouter>,
        );
        expect(await screen.findByTestId('app-shell')).toBeInTheDocument();
        await new Promise((resolve) => setTimeout(resolve, 300));
        runs.push({ locale, journey: `error ${route}`, results: await axe.run(document.body, AXE_OPTIONS) });
        unmount();
      }

      expectNoSeriousViolations(runs);
    });

    it(`light theme on every page [${locale}] has no critical or serious violations`, { timeout: 60_000 }, async () => {
      const runs: AxeRun[] = [];

      for (const route of ['/', '/agents', '/connections', '/runs', '/approvals', '/chat']) {
        const results = await scan(route, locale, {}, { theme: 'light' });
        expect(document.documentElement.getAttribute('data-theme')).toBe('light');
        runs.push({ locale, journey: `light ${route}`, results });
        cleanup();
        document.body.innerHTML = '';
      }

      expectNoSeriousViolations(runs);
    });
  }
});

describe('axe accessibility: global overlays and interaction states', () => {
  for (const locale of LOCALES) {
    it(`command palette, language menu and shortcuts panel [${locale}] are accessible`, async () => {
      const runs: AxeRun[] = [];
      localStorage.setItem('i18nextLng', locale);
      useFixture({});

      render(
        <MemoryRouter initialEntries={['/']}>
          <App />
        </MemoryRouter>,
      );

      const paletteTrigger = await screen.findByTestId('command-palette-trigger');
      expect(await screen.findByTestId('shortcuts-panel')).toBeInTheDocument();

      // 1. Keyboard-shortcuts reference + Command Center baseline.
      runs.push({ locale, journey: 'command center', results: await axe.run(document.body, AXE_OPTIONS) });

      // 2. Command palette open (dialog name, focus trap entry, aria-modal).
      await userEvent.click(paletteTrigger);
      const dialog = await screen.findByTestId('command-palette-dialog');
      expect(dialog).toHaveAttribute('role', 'dialog');
      expect(dialog).toHaveAttribute('aria-modal', 'true');
      expect(dialog).toHaveFocus();
      runs.push({ locale, journey: 'command palette open', results: await axe.run(document.body, AXE_OPTIONS) });

      // Escape closes the dialog and returns focus to its trigger.
      await userEvent.keyboard('{Escape}');
      await waitFor(() => {
        expect(screen.queryByTestId('command-palette-dialog')).not.toBeInTheDocument();
      });
      expect(paletteTrigger).toHaveFocus();

      // 3. Language menu open inside the navigation landmark.
      await userEvent.click(screen.getByTestId('language-switch'));
      expect(screen.getByRole('menu')).toBeInTheDocument();
      runs.push({ locale, journey: 'language menu open', results: await axe.run(document.body, AXE_OPTIONS) });

      expectNoSeriousViolations(runs);
    });

    it(`the Live Browser panel of a waiting run [${locale}] is accessible`, async () => {
      const runs: AxeRun[] = [];
      localStorage.setItem('i18nextLng', locale);
      useFixture({});

      render(
        <MemoryRouter initialEntries={['/runs']}>
          <App />
        </MemoryRouter>,
      );

      await userEvent.click(await screen.findByTestId('open-live-browser-button'));
      expect(await screen.findByTestId('waiting-for-user-banner')).toBeInTheDocument();

      await userEvent.click(screen.getByTestId('resume-button'));
      expect(await screen.findByTestId('resumed-indicator')).toBeInTheDocument();

      // Open a run timeline as well: two lists must stay distinguishable. The
      // row exposes the keyboard/pointer "open" behaviour as a real button.
      await userEvent.click(screen.getByTestId('open-timeline-button'));
      expect(await screen.findByTestId('timeline-list')).toBeInTheDocument();

      runs.push({ locale, journey: 'runs live browser + timeline', results: await axe.run(document.body, AXE_OPTIONS) });
      expectNoSeriousViolations(runs);
    });
  }
});

/* ------------------------------------------------------------------ */
/* Contrast gate: WCAG AA over the real design tokens                 */
/* ------------------------------------------------------------------ */

function hexToRgb(hex: string): [number, number, number] {
  const value = hex.trim().replace('#', '');
  const full =
    value.length === 3
      ? value
          .split('')
          .map((c) => c + c)
          .join('')
      : value;
  return [
    parseInt(full.slice(0, 2), 16),
    parseInt(full.slice(2, 4), 16),
    parseInt(full.slice(4, 6), 16),
  ];
}

function relativeLuminance(hex: string): number {
  const [r, g, b] = hexToRgb(hex).map((channel) => {
    const c = channel / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** WCAG 2.x contrast ratio between two hex colors. */
function contrastRatio(a: string, b: string): number {
  const la = relativeLuminance(a);
  const lb = relativeLuminance(b);
  const lighter = Math.max(la, lb);
  const darker = Math.min(la, lb);
  return (lighter + 0.05) / (darker + 0.05);
}

/** Reads the `--nx-*` token values declared in a stylesheet block. */
function readTokens(css: string, selector: string): Record<string, string> {
  const start = css.indexOf(`${selector} {`);
  expect(start, `token block ${selector} missing from styles.css`).toBeGreaterThan(-1);
  const open = css.indexOf('{', start);
  const close = css.indexOf('\n}', open);
  const body = css.slice(open + 1, close);
  const tokens: Record<string, string> = {};
  for (const match of body.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/--nx-([a-z0-9-]+):\s*([^;]+);/g)) {
    tokens[match[1]] = match[2].trim();
  }
  expect(Object.keys(tokens).length).toBeGreaterThan(5);
  return tokens;
}

describe('WCAG AA contrast for the design tokens (SPEC §8.1, §8.2)', () => {
  const css = readFileSync(stylesPath, 'utf8');

  const themes = [
    { name: 'dark', selector: ':root', dataTheme: 'dark' },
    { name: 'light', selector: '[data-theme="light"]', dataTheme: 'light' },
  ] as const;

  for (const theme of themes) {
    it(`${theme.name} theme meets WCAG AA (4.5:1) for every text on every surface`, () => {
      const t = readTokens(css, theme.selector);
      const surfaces = ['bg', 'surface', 'surface-elevated'];

      const failures: string[] = [];
      const check = (label: string, fg: string, bg: string, min = 4.5) => {
        const ratio = contrastRatio(fg, bg);
        if (ratio < min) {
          failures.push(`${theme.name}: ${label} ${fg} on ${bg} = ${ratio.toFixed(2)}:1 (needs ${min}:1)`);
        }
      };

      for (const surface of surfaces) {
        check(`text on ${surface}`, t.text, t[surface]);
        check(`muted on ${surface}`, t.muted, t[surface]);
      }
      // `--nx-accent-contrast` is the label colour used on the accent and danger fills
      // (styles.css: `button`, `button.btn-danger`, `.skip-link`).
      check('button label on accent fill', t['accent-contrast'], t.accent);
      check('button label on danger fill', t['accent-contrast'], t.danger);
      // Accent text (active nav link) and danger text (error paragraphs) on panels.
      for (const surface of ['bg', 'surface']) {
        check(`accent text on ${surface}`, t.accent, t[surface]);
        check(`danger text on ${surface}`, t.danger, t[surface]);
      }

      expect(failures, failures.join('\n')).toEqual([]);
    });
  }
});

/* ------------------------------------------------------------------ */
/* Journey ↔ contract coupling (docs/API.md)                          */
/* ------------------------------------------------------------------ */

describe('accessibility journeys use the documented API contract only', () => {
  it('every URL requested by the journeys exists in docs/API.md / API_ENDPOINTS', { timeout: 60_000 }, async () => {
    for (const page of PAGES) {
      const results = await scan(page.route, 'ar', page.fixture ?? {});
      expect(results.violations.filter((v) => v.impact === 'critical' || v.impact === 'serious')).toEqual([]);
      cleanup();
      document.body.innerHTML = '';
    }

    const documented = new Set(Object.values(API_ENDPOINTS).map((endpoint) => endpoint.path));
    const unmatched = new Set<string>();

    for (const url of new Set(requestedUrls)) {
      const withoutQuery = url.split('?')[0];
      const matched = [...documented].some((path) => {
        // `/api/runs/{id}/events` matches `/api/runs/run_1/events`.
        const pattern = new RegExp(`^${path.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\\\{[^}]+\\\}/g, '[^/]+')}$`);
        return pattern.test(withoutQuery);
      });
      if (!matched) unmatched.add(withoutQuery);
    }

    expect([...unmatched]).toEqual([]);
  });
});
