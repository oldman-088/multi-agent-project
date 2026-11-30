/**
 * Transient copy must be announced, not only painted (SPEC §8.2 “aria-live”,
 * WCAG 4.1.3 Status Messages) — in every one of the three languages.
 *
 * The loading messages of the Agents and Chat screens used to be hard-coded
 * English `<p>` elements with no semantics at all: a screen reader user got no
 * feedback while the request was in flight, and an Arabic or Persian user got
 * “Loading agents…”. Both halves are asserted here, on the real components.
 */
import type { ReactElement } from 'react';
import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AgentsPage } from '../pages/Agents';
import { ChatPage } from '../pages/Chat';
import { UiPreferencesProvider } from '../i18n/context';
import { TRANSLATIONS, type Locale } from '../i18n/translations';
import { AXE_OPTIONS } from '../test/axe';

const here = dirname(fileURLToPath(import.meta.url));
const stylesPath = resolve(here, '..', 'styles.css');

/** A request that never answers, so the loading state is still on screen. */
function pendingFetch() {
  return vi.fn(() => new Promise<Response>(() => undefined));
}

function mount(ui: ReactElement, locale: Locale) {
  localStorage.setItem('i18nextLng', locale);
  return render(
    <UiPreferencesProvider>
      <MemoryRouter initialEntries={['/']}>{ui}</MemoryRouter>
    </UiPreferencesProvider>,
  );
}

describe('loading messages are live regions and translated', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.stubGlobal('fetch', pendingFetch());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    document.documentElement.removeAttribute('lang');
    document.documentElement.removeAttribute('dir');
  });

  for (const locale of ['ar', 'en', 'fa'] as const) {
    it(`announces the agents loading message in ${locale}`, async () => {
      mount(<AgentsPage />, locale);
      const status = await screen.findByTestId('agents-loading');
      expect(status).toHaveTextContent(TRANSLATIONS[locale].loadingAgents);
      expect(status).toHaveAttribute('role', 'status');
      expect(status).toHaveAttribute('aria-live', 'polite');
      expect(document.documentElement.getAttribute('lang')).toBe(locale);
      expect(document.documentElement.getAttribute('dir')).toBe(locale === 'en' ? 'ltr' : 'rtl');
    });

    it(`announces the conversation loading message in ${locale}`, async () => {
      mount(<ChatPage conversationId="default" />, locale);
      const status = await screen.findByTestId('chat-loading');
      expect(status).toHaveTextContent(TRANSLATIONS[locale].loadingConversation);
      expect(status).toHaveAttribute('role', 'status');
      expect(status).toHaveAttribute('aria-live', 'polite');
    });
  }

  it('keeps every status and alert region wired on the pages that report progress', () => {
    // A role that was deleted from a source file would otherwise only show up as
    // a silent regression in assistive technology, never as a failing assertion.
    const sources: Record<string, string> = {
      Agents: readFileSync(join(here, '..', 'pages', 'Agents.tsx'), 'utf8'),
      Chat: readFileSync(join(here, '..', 'pages', 'Chat.tsx'), 'utf8'),
      Runs: readFileSync(join(here, '..', 'pages', 'Runs.tsx'), 'utf8'),
      Approvals: readFileSync(join(here, '..', 'pages', 'Approvals.tsx'), 'utf8'),
      Connections: readFileSync(join(here, '..', 'pages', 'Connections.tsx'), 'utf8'),
      FirstRun: readFileSync(join(here, '..', 'pages', 'FirstRun.tsx'), 'utf8'),
    };

    for (const [name, source] of Object.entries(sources)) {
      expect(source, `${name} must announce its errors with role="alert"`).toContain('role="alert"');
    }
    expect(sources.Agents).toMatch(/role="status"[\s\S]*aria-live="polite"/);
    expect(sources.Chat).toMatch(/role="status"[\s\S]*aria-live="polite"/);
    expect(sources.Runs).toContain('data-testid="resumed-indicator"');
    expect(sources.Approvals).toContain('data-testid="approval-toast"');
  });

  it('passes axe with the status roles in place', async () => {
    localStorage.setItem('nexusTheme', 'dark');
    mount(<AgentsPage />, 'ar');
    await waitFor(() => expect(screen.getByTestId('agents-page')).toBeInTheDocument());
    const results = await axe.run(document.body, AXE_OPTIONS);
    const blocking = results.violations.filter(
      (violation) => violation.impact === 'critical' || violation.impact === 'serious',
    );
    expect(blocking).toEqual([]);
  });

  it('still ships the stylesheet that styles the live region and the skip link', () => {
    const css = readFileSync(stylesPath, 'utf8');
    for (const selector of ['.skip-link', '.skip-link:focus', '.ltr-island']) {
      expect(css, `${selector} must exist for RTL accessibility`).toContain(selector);
    }
  });
});
