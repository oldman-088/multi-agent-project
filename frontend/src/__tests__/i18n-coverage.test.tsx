/**
 * Tri-locale coverage and RTL gate for the dashboard (SPEC §8.2, §9).
 *
 * `scripts/check-i18n.mjs` is the authority for what "complete" means; this suite
 * is what makes that authority trustworthy from inside the test run:
 *
 * 1. the catalogues themselves — `ar`/`en`/`fa` share one key set, no value is
 *    empty, placeholders match, and the app dictionary
 *    (`frontend/src/i18n/translations.ts`) never drifts from the JSON files
 *    (`apps/web/src/i18n/locales/*.json`) that other surfaces consume;
 * 2. no dead copy — every key is rendered by a screen, and every key a screen
 *    renders exists in all three languages;
 * 3. the CLI gate really runs, and really fails: the negative-control fixture in
 *    `tests/fixtures/i18n/incomplete` must light up every issue kind the gate
 *    claims to detect, so a rule that silently stops firing turns CI red instead
 *    of silently green;
 * 4. the rendered result — each screen is mounted in every locale and checked for
 *    the English strings it must no longer contain, for Arabic/Persian copy leaking
 *    into English, and for an RTL document that really renders RTL text.
 */
import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { LOCALE_DIR, TRANSLATIONS, type Locale, type TranslationKey } from '../i18n/translations';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '..', '..', '..');
const frontendSrc = join(repoRoot, 'frontend', 'src');
const i18nGate = join(repoRoot, 'scripts', 'check-i18n.mjs');
const localeDir = join(repoRoot, 'apps', 'web', 'src', 'i18n', 'locales');
const fixtureRoot = join(repoRoot, 'tests', 'fixtures', 'i18n', 'incomplete');

const LOCALES = ['ar', 'en', 'fa'] as const;
const ARABIC_SCRIPT = /[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]/;

/**
 * Copy that was once hard-coded in the screens. It must never appear again on an
 * Arabic or Persian page — this list is the regression guard behind the audit.
 */
const FORMERLY_HARD_CODED = [
  'Loading agents',
  'Loading conversation',
  'No agents yet',
  'No messages yet',
  'Start the conversation',
  'Type a message',
  'Retry',
  'Delete agent',
  'Pairing code',
  'Failed to load',
  'Failed to create',
  'Failed to delete',
  'Failed to send',
  'Failed to approve',
  'Failed to start pairing',
  'Failed to pair device',
  'Failed to revoke',
  'Failed to resume',
  'Failed to save',
  'Authentication failed',
  'Network request failed',
];

function jsonCatalogue(locale: Locale): Record<string, string> {
  return JSON.parse(readFileSync(join(localeDir, `${locale}.json`), 'utf8')) as Record<string, string>;
}

function keysOf(locale: Locale): string[] {
  return Object.keys(TRANSLATIONS[locale]);
}

function placeholderTokens(value: string): string[] {
  return [...value.matchAll(/[{}]{1,2}\s*([A-Za-z0-9_.-]+)\s*[{}]{1,2}/g)]
    .map((match) => match[1] as string)
    .sort();
}

/**
 * Every non-test source file the CLI audit is allowed to look at — the same
 * exclusion list, mirrored so this suite and `scripts/check-i18n.mjs` disagree
 * loudly instead of silently if one of them starts skipping real screens.
 */
function auditedSources(): string[] {
  const out: string[] = [];
  const walk = (dir: string): void => {
    for (const entry of readdirSync(dir).sort()) {
      const full = join(dir, entry);
      if (statSync(full).isDirectory()) {
        walk(full);
        continue;
      }
      if (!/\.(ts|tsx)$/.test(entry)) continue;
      const rel = relative(frontendSrc, full);
      if (
        rel.includes('__tests__') ||
        /\.(test|spec)\.[tm]sx?$/.test(rel) ||
        rel.startsWith('test/') ||
        rel === join('i18n', 'translations.ts')
      ) {
        continue;
      }
      out.push(readFileSync(full, 'utf8'));
    }
  };
  walk(frontendSrc);
  return out;
}

describe('tri-locale catalogues are complete and identical in shape', () => {
  it('defines exactly the same key set in ar, en and fa', () => {
    const reference = [...keysOf('en')].sort();
    expect(reference.length).toBeGreaterThan(80);
    for (const locale of LOCALES) {
      expect([...keysOf(locale)].sort(), `${locale} key set`).toEqual(reference);
    }
  });

  it('has a non-empty string for every key of every locale', () => {
    for (const locale of LOCALES) {
      for (const key of keysOf(locale)) {
        const value = TRANSLATIONS[locale][key as TranslationKey] as string;
        expect(typeof value, `${locale}.${key} must be a string`).toBe('string');
        expect(value.trim().length, `${locale}.${key} must not be empty`).toBeGreaterThan(0);
      }
    }
  });

  it('keeps placeholder tokens identical to the English reference', () => {
    for (const key of keysOf('en')) {
      const expected = placeholderTokens(TRANSLATIONS.en[key as TranslationKey]);
      for (const locale of LOCALES) {
        const value = TRANSLATIONS[locale][key as TranslationKey] as string;
        expect(placeholderTokens(value), `${locale}.${key} placeholders`).toEqual(expected);
      }
    }
  });

  it('matches the JSON catalogues consumed by other surfaces, key for key and value for value', () => {
    for (const locale of LOCALES) {
      const json = jsonCatalogue(locale);
      const dictionary = TRANSLATIONS[locale] as unknown as Record<string, string>;
      expect(Object.keys(json).sort(), `${locale}.json key set`).toEqual(Object.keys(dictionary).sort());
      for (const key of Object.keys(json)) {
        expect(json[key], `${locale}.json "${key}" drifted from translations.ts`).toBe(dictionary[key]);
      }
    }
  });

  it('holds no copy borrowed from another language', () => {
    for (const locale of LOCALES) {
      for (const key of keysOf(locale)) {
        const value = TRANSLATIONS[locale][key as TranslationKey] as string;
        if (locale === 'en') {
          expect(ARABIC_SCRIPT.test(value), `en."${key}" must be English only: "${value}"`).toBe(false);
          continue;
        }
        expect(ARABIC_SCRIPT.test(value), `${locale}."${key}" was never translated: "${value}"`).toBe(true);
      }
    }
  });
});

describe('every catalogue key is live UI copy', () => {
  it('is rendered by at least one screen (no dead copy)', () => {
    const joined = auditedSources().join('\n');
    for (const key of keysOf('en')) {
      expect(new RegExp(`['"\`]${key}['"\`]`).test(joined), `no screen renders "${key}"`).toBe(true);
    }
  });

  it('exists in all three catalogues for every key the screens name', () => {
    const used = new Set<string>();
    for (const text of auditedSources()) {
      for (const match of text.matchAll(/\bt\(\s*['"]([A-Za-z0-9_]+)['"]\s*[,)]/g)) {
        used.add(match[1] as string);
      }
      for (const match of text.matchAll(/translationKey[^A-Za-z0-9]{0,4}['"]([A-Za-z0-9_]+)['"]/g)) {
        used.add(match[1] as string);
      }
    }
    expect(used.size).toBeGreaterThan(60);
    for (const locale of LOCALES) {
      const missing = [...used].filter((key) => !keysOf(locale).includes(key)).sort();
      expect(missing, `keys rendered by the UI but absent from ${locale}`).toEqual([]);
    }
  });
});

describe('scripts/check-i18n.mjs gates completeness in CI', () => {
  function runGate(args: string[]): { status: number; stdout: string; stderr: string } {
    try {
      const stdout = execFileSync(process.execPath, [i18nGate, ...args], {
        cwd: repoRoot,
        encoding: 'utf8',
      });
      return { status: 0, stdout, stderr: '' };
    } catch (error) {
      const failure = error as { status?: number; stdout?: string; stderr?: string };
      return { status: failure.status ?? 1, stdout: failure.stdout ?? '', stderr: failure.stderr ?? '' };
    }
  }

  it('passes on the real tree', () => {
    const result = runGate([]);
    expect(result.stderr, result.stderr).toBe('');
    expect(result.status).toBe(0);
    expect(result.stdout).toContain('check-i18n: OK');
  });

  it('reports every issue kind on the negative-control fixture', () => {
    const result = runGate([
      '--locales-dir',
      join(fixtureRoot, 'locales'),
      '--frontend-src',
      join(fixtureRoot, 'src'),
      '--json',
    ]);
    expect(result.status).toBe(1);
    const report = JSON.parse(result.stdout) as {
      ok: boolean;
      issues: Array<{ kind: string; locale: string; key?: string; message: string }>;
    };
    expect(report.ok).toBe(false);
    const kinds = new Set(report.issues.map((issue) => issue.kind));
    for (const kind of [
      'missing-key',
      'extra-key',
      'empty-value',
      'script-mismatch',
      'untranslated-ui-string',
      'untranslated-attribute',
      'direction-hardcoded',
      'island-missing-dir',
      'unused-key',
    ]) {
      expect(kinds.has(kind), `the gate must still detect "${kind}"`).toBe(true);
    }
    // Each missing-locale file must be named, so a rename cannot pass silently.
    expect(report.issues.some((issue) => issue.kind === 'missing-key' && issue.key === 'emptyList')).toBe(true);
  });

  it('refuses an i18n-audit suppression that carries no reason', () => {
    const dir = mkdtempSync(join(tmpdir(), 'i18n-audit-'));
    const localesDir = join(dir, 'locales');
    const srcDir = join(dir, 'src');
    mkdirSync(localesDir, { recursive: true });
    mkdirSync(srcDir, { recursive: true });
    for (const locale of LOCALES) {
      const value = locale === 'en' ? 'Save' : locale === 'ar' ? 'حفظ' : 'ذخیره';
      writeFileSync(join(localesDir, `${locale}.json`), JSON.stringify({ saveButton: value }));
    }
    writeFileSync(
      join(srcDir, 'Broken.tsx'),
      [
        'export function Broken() {',
        '  return (',
        '    <p>',
        '      {/* i18n-audit: allow */}',
        '      Orphan English copy',
        '    </p>',
        '  );',
        '}',
        '',
      ].join('\n'),
    );
    const result = runGate(['--locales-dir', localesDir, '--frontend-src', srcDir, '--json']);
    expect(result.status).toBe(1);
    const report = JSON.parse(result.stdout) as { issues: Array<{ message: string }> };
    expect(report.issues.some((issue) => issue.message.includes('must state the reason'))).toBe(true);
  });
});

/* ------------------------------------------------------------------ */
/* Rendered proof: the strings on screen come from the active locale   */
/* ------------------------------------------------------------------ */

function jsonResp(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => (body === undefined ? '' : JSON.stringify(body)),
  };
}

function respond(url: string) {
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
  if (url === '/api/agents') {
    return jsonResp([
      {
        id: 'agent_1',
        name: 'Research Agent',
        goal: 'Research topics end to end.',
        runtime: 'native',
        created_at: '2026-11-28T00:00:00Z',
        updated_at: '2026-11-28T00:00:00Z',
      },
    ]);
  }
  if (url === '/api/runs') {
    return jsonResp([
      {
        id: 'run_1',
        agent_id: 'agent_1',
        status: 'waiting_for_user',
        created_at: '2026-11-28T00:00:00Z',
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
        arguments: {},
        status: 'pending',
        created_at: '2026-11-28T00:00:00Z',
      },
    ]);
  }
  if (url === '/api/connections/browser/devices') {
    return jsonResp([
      {
        id: 'dev_1',
        name: 'Browser Device',
        userscript_version: '1.0.0',
        state: 'READY',
        revoked: false,
        last_seen_at: '2026-11-28T00:00:00Z',
        created_at: '2026-11-28T00:00:00Z',
      },
    ]);
  }
  return jsonResp([]);
}

const SCREENS: Array<{ route: string; ready: string; headingKey: TranslationKey }> = [
  { route: '/', ready: 'command-center-heading', headingKey: 'commandCenterHeading' },
  { route: '/login', ready: 'login-heading', headingKey: 'loginHeading' },
  { route: '/chat', ready: 'chat-heading', headingKey: 'chatHeading' },
  { route: '/agents', ready: 'agents-heading', headingKey: 'agentsHeading' },
  { route: '/connections', ready: 'connections-heading', headingKey: 'connectionsHeading' },
  { route: '/runs', ready: 'runs-heading', headingKey: 'runsHeading' },
  { route: '/approvals', ready: 'approvals-heading', headingKey: 'approvalsHeading' },
];

async function mountScreen(locale: Locale, route: string): Promise<void> {
  localStorage.setItem('i18nextLng', locale);
  render(
    <MemoryRouter initialEntries={[route]}>
      <App />
    </MemoryRouter>,
  );
  await waitFor(() => expect(screen.getByTestId('app-shell')).toBeInTheDocument());
}

describe('rendered screens speak the active locale', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => respond(url)),
    );
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    document.documentElement.removeAttribute('dir');
    document.documentElement.removeAttribute('lang');
  });

  for (const locale of LOCALES) {
    for (const screenCase of SCREENS) {
      it(`${screenCase.route || '/'} renders in ${locale} (${LOCALE_DIR[locale]}) with catalogue copy only`, async () => {
        await mountScreen(locale, screenCase.route);
        expect(await screen.findByTestId(screenCase.ready)).toBeInTheDocument();

        // The document attributes follow the active language (SPEC §8.2 RTL).
        expect(document.documentElement.getAttribute('lang')).toBe(locale);
        expect(document.documentElement.getAttribute('dir')).toBe(LOCALE_DIR[locale]);

        const pageText = (screen.getByTestId('app-shell').textContent ?? '').replace(/\s+/g, ' ');

        // 1. The heading is the locale's own string, not an English fallback.
        expect(pageText).toContain(TRANSLATIONS[locale][screenCase.headingKey]);
        // 2. Navigation is translated too, on every screen.
        expect(pageText).toContain(TRANSLATIONS[locale].navApprovals);

        if (locale !== 'en') {
          for (const literal of FORMERLY_HARD_CODED) {
            expect(pageText.includes(literal), `${locale} page leaked "${literal}"`).toBe(false);
          }
          // 3. An RTL page must actually be RTL text, not Latin-only copy.
          expect(ARABIC_SCRIPT.test(pageText), `${locale} page renders no Arabic-script text`).toBe(true);
        } else {
          // 4. The English page must not lean on Arabic to stay readable.
          expect(/[\u0600-\u06FF]/.test(pageText), `en page leaked Arabic-script copy`).toBe(false);
        }
      });
    }
  }

  it('renders the agents screen loading, empty and row copy from the catalogue', async () => {
    for (const locale of LOCALES) {
      localStorage.clear();
      await mountScreen(locale, '/agents');
      const dictionary = TRANSLATIONS[locale];
      await waitFor(() =>
        expect(screen.getByTestId('agents-page').textContent).toContain(dictionary.createAgentButton),
      );
      // Row actions and status copy are translated, and the English originals are gone.
      expect(screen.getByTestId('agents-page').textContent).toContain(dictionary.deleteAgentButton);
      if (locale !== 'en') {
        expect(screen.getByTestId('agents-page').textContent).not.toMatch(
          /Loading agents|No agents yet|Retry|Delete\b/,
        );
      }
      cleanup();
    }
  });

  it('shows the localized network-failure copy when the transport fails', async () => {
    localStorage.setItem('i18nextLng', 'en');
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('offline');
      }),
    );
    await mountScreen('en', '/agents');
    expect(await screen.findByTestId('agents-load-error')).toBeInTheDocument();
    // The client generated this failure and paired it with `errorNetwork`, so the
    // banner reads as UI copy instead of the English transport diagnostic.
    expect(screen.getByTestId('agents-load-error').textContent).toContain(
      TRANSLATIONS.en.errorNetwork,
    );
    expect(screen.getByTestId('agents-load-error').textContent).not.toContain(
      'Network request failed',
    );
  });

  it('labels the language menu accessibly in the active locale', async () => {
    for (const locale of LOCALES) {
      localStorage.clear();
      await mountScreen(locale, '/');
      const trigger = screen.getByTestId('language-switch');
      expect(trigger).toHaveAccessibleName(TRANSLATIONS[locale].languageLabel);
      expect(trigger).toHaveAttribute('aria-haspopup', 'menu');
      cleanup();
    }
  });
});
