import { expect, type Page } from '@playwright/test';

export const A11Y_LOCALES = ['ar', 'en', 'fa'] as const;
export type A11yLocale = (typeof A11Y_LOCALES)[number];
export type ExpectedDir = 'rtl' | 'ltr';

export function expectedDirectionForLocale(locale: A11yLocale): ExpectedDir {
  return locale === 'en' ? 'ltr' : 'rtl';
}

export interface MainPageDefinition {
  slug: string;
  name: string;
  path: string;
  readyTestId: string;
}

export const MAIN_PAGES: readonly MainPageDefinition[] = [
  {
    slug: 'command-center',
    name: 'Command Center',
    path: '/command-center',
    readyTestId: 'command-center-heading',
  },
  {
    slug: 'chat',
    name: 'Chat',
    path: '/chat',
    readyTestId: 'chat-heading',
  },
  {
    slug: 'agents',
    name: 'Agents',
    path: '/agents',
    readyTestId: 'agents-heading',
  },
  {
    slug: 'connections',
    name: 'Connections',
    path: '/connections',
    readyTestId: 'connections-heading',
  },
  {
    slug: 'runs',
    name: 'Runs',
    path: '/runs',
    readyTestId: 'runs-heading',
  },
  {
    slug: 'approvals',
    name: 'Approvals',
    path: '/approvals',
    readyTestId: 'approvals-heading',
  },
  {
    slug: 'login',
    name: 'Login',
    path: '/login',
    readyTestId: 'login-heading',
  },
] as const;

export const FIRST_RUN_PAGE: MainPageDefinition = {
  slug: 'first-run',
  name: 'First-Run Setup',
  path: '/',
  readyTestId: 'first-run-heading',
};

/**
 * Route aliases defined in `frontend/src/App.tsx` that render the same views as
 * entries in `MAIN_PAGES` / `FIRST_RUN_PAGE`. Used by the route-completeness guard.
 */
export const APP_ROUTE_ALIASES: ReadonlySet<string> = new Set([
  '/',
  '/dashboard',
  '*',
]);

export interface MockApiOptions {
  initialized?: boolean;
  emergencyEngaged?: boolean;
}

const OWNER_USER = {
  id: 'usr_owner_01',
  email: 'owner@nexus.local',
  role: 'owner',
  organization_id: 'org_nexus_01',
};

const AGENTS_FIXTURE = [
  {
    id: 'agent_orchestrator_01',
    name: 'Research Coordinator',
    goal: 'Synthesize multi-source technical documentation with citations.',
    runtime: 'native',
    created_at: '2026-11-29T08:00:00Z',
    updated_at: '2026-11-29T08:00:00Z',
  },
  {
    id: 'agent_qa_02',
    name: 'Accessibility Verifier',
    goal: 'Audit WCAG 2.2 AA compliance across RTL and LTR screens.',
    runtime: 'software_team',
    created_at: '2026-11-29T08:15:00Z',
    updated_at: '2026-11-29T08:15:00Z',
  },
];

const RUNS_FIXTURE = [
  {
    id: 'run_live_01',
    agent_id: 'agent_orchestrator_01',
    status: 'waiting_for_user',
    created_at: '2026-11-29T08:30:00Z',
  },
  {
    id: 'run_completed_02',
    agent_id: 'agent_qa_02',
    status: 'completed',
    created_at: '2026-11-29T08:10:00Z',
  },
];

const RUN_EVENTS_FIXTURE = [
  {
    event_id: 'evt_01',
    run_id: 'run_live_01',
    sequence: 1,
    event_type: 'run.started',
    payload: { agent_id: 'agent_orchestrator_01' },
    created_at: '2026-11-29T08:30:01Z',
  },
  {
    event_id: 'evt_02',
    run_id: 'run_live_01',
    sequence: 2,
    event_type: 'run.waiting_for_user',
    payload: { reason: 'Owner confirmation requested' },
    created_at: '2026-11-29T08:30:05Z',
  },
];

const APPROVALS_FIXTURE = [
  {
    id: 'apr_pending_01',
    run_id: 'run_live_01',
    agent_id: 'agent_orchestrator_01',
    tool_name: 'workspace.write_summary',
    action_type: 'tool_call',
    arguments: { path: 'docs/summary.md' },
    status: 'pending',
    created_at: '2026-11-29T08:31:00Z',
  },
];

const BROWSER_DEVICES_FIXTURE = [
  {
    id: 'dev_bridge_01',
    name: 'Workstation Chromium Profile',
    userscript_version: '1.2.0',
    state: 'READY',
    revoked: false,
    last_seen_at: '2026-11-29T08:35:00Z',
    created_at: '2026-11-29T08:00:00Z',
  },
];

const MESSAGES_FIXTURE = [
  {
    id: 'msg_01',
    conversation_id: 'default',
    role: 'user',
    content: 'Check system status and active agent readiness.',
    created_at: '2026-11-29T08:25:00Z',
  },
  {
    id: 'msg_02',
    conversation_id: 'default',
    role: 'assistant',
    content: 'All agents and paired browser bridge connections are healthy and ready.',
    created_at: '2026-11-29T08:25:03Z',
  },
];

export async function installMockApiFixtures(
  page: Page,
  options: MockApiOptions = {},
): Promise<void> {
  const initialized = options.initialized ?? true;
  const emergencyEngaged = options.emergencyEngaged ?? false;

  await page.route(
    (url) => url.pathname === '/api' || url.pathname.startsWith('/api/'),
    async (route) => {
      const url = new URL(route.request().url());
      const path = url.pathname;

    const fulfillJson = (body: unknown, status = 200) =>
      route.fulfill({
        status,
        contentType: 'application/json',
        body: JSON.stringify(body),
      });

    if (path === '/api/health') {
      return fulfillJson({
        status: 'ok',
        database: 'ok',
        bridge: 'ready',
        emergency_stop: emergencyEngaged,
      });
    }
    if (path === '/api/auth/status') {
      return fulfillJson({ initialized });
    }
    if (path === '/api/auth/me') {
      return initialized
        ? fulfillJson(OWNER_USER)
        : fulfillJson({ detail: 'Not authenticated' }, 401);
    }
    if (path === '/api/system/emergency-stop') {
      return fulfillJson({ engaged: emergencyEngaged, reason: null });
    }
    if (path === '/api/agents') {
      return fulfillJson(AGENTS_FIXTURE);
    }
    if (path === '/api/runs') {
      return fulfillJson(RUNS_FIXTURE);
    }
    if (/^\/api\/runs\/[^/]+\/events$/.test(path)) {
      return fulfillJson(RUN_EVENTS_FIXTURE);
    }
    if (path === '/api/approvals') {
      return fulfillJson(APPROVALS_FIXTURE);
    }
    if (path === '/api/connections/browser/devices') {
      return fulfillJson(BROWSER_DEVICES_FIXTURE);
    }
    if (/^\/api\/conversations\/[^/]+\/messages$/.test(path)) {
      return fulfillJson(MESSAGES_FIXTURE);
    }
    return fulfillJson([]);
  });
}

export async function expectHtmlLanguageAndDirection(
  page: Page,
  locale: A11yLocale,
): Promise<void> {
  const expectedDir = expectedDirectionForLocale(locale);
  await expect(page.locator('html')).toHaveAttribute('lang', locale);
  await expect(page.locator('html')).toHaveAttribute('dir', expectedDir);
}

/**
 * Verifies real-browser geometric RTL/LTR mirroring on the application header:
 * in LTR (`en`), primary navigation sits on the inline-start (left) edge and
 * controls sit on the inline-end (right) edge; in RTL (`ar`, `fa`), their
 * horizontal positions reverse.
 */
export async function expectMirroredHeaderLayout(
  page: Page,
  locale: A11yLocale,
): Promise<void> {
  const navBox = await page.locator('.app-nav').boundingBox();
  const controlsBox = await page.locator('.app-header > .header-controls').boundingBox();

  expect(navBox, 'app-nav bounding box must exist').not.toBeNull();
  expect(controlsBox, 'header-controls bounding box must exist').not.toBeNull();

  if (expectedDirectionForLocale(locale) === 'rtl') {
    expect(
      navBox!.x,
      `Expected RTL header (.app-nav on right of .header-controls) for locale "${locale}"`,
    ).toBeGreaterThan(controlsBox!.x);
  } else {
    expect(
      navBox!.x,
      `Expected LTR header (.app-nav on left of .header-controls) for locale "${locale}"`,
    ).toBeLessThan(controlsBox!.x);
  }
}

export interface OpenPageOptions extends MockApiOptions {
  theme?: 'dark' | 'light';
}

export async function openMainPage(
  page: Page,
  destination: MainPageDefinition,
  locale: A11yLocale,
  options: OpenPageOptions = {},
): Promise<void> {
  await installMockApiFixtures(page, options);
  const theme = options.theme ?? 'dark';

  await page.addInitScript(
    ({ initialLocale, initialTheme }) => {
      localStorage.setItem('i18nextLng', initialLocale);
      localStorage.setItem('nexusTheme', initialTheme);
    },
    { initialLocale: locale, initialTheme: theme },
  );

  await page.goto(destination.path);
  await expect(page.getByTestId('app-shell')).toBeVisible();
  await expect(page.getByTestId(destination.readyTestId)).toBeVisible();
  await expectHtmlLanguageAndDirection(page, locale);
  await expectMirroredHeaderLayout(page, locale);
}
