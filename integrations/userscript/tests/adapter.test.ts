// Adapter-as-data contract tests (SPEC §6 Phase 1.3 "Adapters as data").
//
// The shipped YAML is the product here: these tests prove the mock adapter loads,
// every declared selector is what the mock page actually exposes, and a malformed
// document is rejected with a specific reason rather than half-applied.

import { describe, expect, it } from 'vitest';
import {
  AdapterValidationError,
  REQUIRED_SELECTORS,
  assertOriginAllowed,
  assertSelectorsPresent,
  loadAdapterFromBridgePayload,
  loadAdapterFromYaml,
  runSelectorTest,
  validateAdapterDocument,
} from '../src/core/adapter';
import { parseYamlSubset } from '../src/core/yaml';
import { NexusError } from '../src/core/errors';
import { mockAdapter, readAdapterYaml, renderMockPage } from './fixtures';

describe('YAML subset parser', () => {
  it('parses the shipped mock adapter into the shape the schema expects', () => {
    const parsed = parseYamlSubset(readAdapterYaml('mock')) as Record<string, any>;
    expect(parsed.provider).toBe('mock');
    expect(parsed.selectors.input).toBe('#prompt-textarea');
    expect(parsed.completion.stable_ms).toBe(250);
    expect(parsed.completion.timeout_ms).toBe(30000);
    expect(parsed.capabilities.streaming).toBe('supported');
    expect(Array.isArray(parsed.stop_selectors)).toBe(true);
    expect(parsed.stop_selectors).toHaveLength(3);
    expect(parsed.capabilities.failure_states[0]).toEqual({
      selector: '.session-expired-banner',
      error: 'SESSION_EXPIRED',
      page_state: 'needs_human',
    });
  });

  it('parses quoted, comment-bearing, and flow-sequence scalars', () => {
    const parsed = parseYamlSubset(
      [
        '# leading comment',
        'provider: "quoted # not a comment"',
        'origins: [http://a.local, http://b.local]',
        'selectors:',
        "  input: '#prompt'   # trailing comment",
        "  send: 'button[type=\"submit\"]'",
        'completion:',
        '  stable_ms: 250',
        '  timeout_ms: 30000',
      ].join('\n'),
    ) as Record<string, any>;
    expect(parsed.provider).toBe('quoted # not a comment');
    expect(parsed.origins).toEqual(['http://a.local', 'http://b.local']);
    expect(parsed.selectors.input).toBe('#prompt');
    expect(parsed.selectors.send).toBe('button[type="submit"]');
    expect(parsed.completion.stable_ms).toBe(250);
  });

  it('refuses tabs for indentation instead of guessing', () => {
    expect(() => parseYamlSubset('provider:\n\tmock\n')).toThrow(/Tabs are not allowed/);
  });
});

describe('adapter schema validation', () => {
  it('loads the shipped mock adapter', () => {
    const adapter = mockAdapter();
    expect(adapter.provider).toBe('mock');
    expect(adapter.version).toBe(1);
    expect(adapter.origins).toContain('http://mock.local');
    expect(adapter.capabilities.usage_reporting).toBe('unsupported');
    expect(adapter.capabilities.failure_states).toHaveLength(8);
  });

  it('maps every stop screen the specification names to a typed error', () => {
    // SPEC §6 Phase 1.3 names three stop screens: a CAPTCHA/challenge, a login
    // wall, and a terms prompt. Each one has to be a declared failure state, so
    // the script refuses to act instead of trying to clear it.
    const adapter = mockAdapter();
    const rules = adapter.capabilities.failure_states ?? [];
    const bySelector = new Map(rules.map((rule) => [rule.selector, rule]));
    expect(bySelector.get('.captcha-challenge')?.error).toBe('USER_ACTION_REQUIRED');
    expect(bySelector.get('.login-wall')?.error).toBe('SESSION_EXPIRED');
    expect(bySelector.get('.terms-prompt')?.error).toBe('USER_ACTION_REQUIRED');
    expect(bySelector.get('.terms-prompt')?.pageState).toBe('needs_human');
  });

  it('loads the shipped generic adapter', () => {
    const adapter = mockAdapter('generic');
    expect(adapter.provider).toBe('generic');
    expect(adapter.capabilities.streaming).toBe('partial');
    expect(adapter.capabilities.agent_mode).toBe('unsupported');
  });

  it('rejects a missing required selector', () => {
    const yaml = readAdapterYaml('mock').replace('  send: "#send-button"\n', '');
    expect(() => loadAdapterFromYaml(yaml)).toThrow(AdapterValidationError);
    try {
      loadAdapterFromYaml(yaml);
    } catch (error) {
      expect((error as AdapterValidationError).problems.join(' ')).toContain('selectors.send');
    }
  });

  it('rejects an unknown root property', () => {
    const document = { ...(parseYamlSubset(readAdapterYaml('mock')) as object), surprise: true };
    expect(() => validateAdapterDocument(document)).toThrow(/unexpected root property/);
  });

  it('rejects a dishonest capability value', () => {
    const yaml = readAdapterYaml('mock').replace('streaming: supported', 'streaming: definitely');
    expect(() => loadAdapterFromYaml(yaml)).toThrow(/capabilities.streaming/);
  });

  it('rejects a non-unsupported usage_reporting capability', () => {
    const yaml = readAdapterYaml('mock').replace('usage_reporting: unsupported', 'usage_reporting: supported');
    expect(() => loadAdapterFromYaml(yaml)).toThrow(/usage_reporting must be "unsupported"/);
  });

  it('rejects a completion block below the minimums', () => {
    const yaml = readAdapterYaml('mock').replace('stable_ms: 250', 'stable_ms: 10');
    expect(() => loadAdapterFromYaml(yaml)).toThrow(/stable_ms must be an integer >= 50/);
  });

  it('rejects an empty stop_selector list', () => {
    const yaml = readAdapterYaml('mock').replace(
      /stop_selectors:\n(?:  - .*\n)+/,
      'stop_selectors: []\n',
    );
    expect(() => loadAdapterFromYaml(yaml)).toThrow(/stop_selectors must be a non-empty array/);
  });

  it('loads an adapter from the bridge payload and cross-checks the provider name', () => {
    const payload = { provider: 'mock', version: 4, yaml: readAdapterYaml('mock') };
    const adapter = loadAdapterFromBridgePayload(payload);
    expect(adapter.version).toBe(4);
    expect(adapter.provider).toBe('mock');
    expect(() => loadAdapterFromBridgePayload({ provider: 'claude', yaml: readAdapterYaml('mock') })).toThrow(
      /does not match/,
    );
    expect(() => loadAdapterFromBridgePayload({ provider: 'mock' })).toThrow(/must carry the adapter YAML/);
  });
});

describe('selector helpers against the mock page', () => {
  it('passes the selector test on the intact mock page', () => {
    renderMockPage();
    const result = runSelectorTest(mockAdapter());
    expect(result.ok).toBe(true);
    for (const name of REQUIRED_SELECTORS) expect(result.results[name]).toBe(true);
  });

  it('fails the selector test after a provider redesign, naming the selector', () => {
    renderMockPage();
    document.getElementById('prompt-textarea')?.setAttribute('id', 'prompt-input-v2');
    const result = runSelectorTest(mockAdapter());
    expect(result.ok).toBe(false);
    expect(result.results.input).toBe(false);

    expect(() => assertSelectorsPresent(mockAdapter(), ['input'])).toThrow(NexusError);
    try {
      assertSelectorsPresent(mockAdapter(), ['input']);
    } catch (error) {
      const typed = error as NexusError;
      expect(typed.code).toBe('SELECTOR_NOT_FOUND');
      expect(typed.selector).toBe('input');
      // The detail names the selector, never quotes page text.
      expect(typed.detail).not.toMatch(/prompt-input-v2/);
    }
  });

  it('enforces the adapter origin allow-list', () => {
    const adapter = mockAdapter();
    expect(() => assertOriginAllowed(adapter, 'http://mock.local')).not.toThrow();
    expect(() => assertOriginAllowed(adapter, 'http://mock.local/')).not.toThrow();
    expect(() => assertOriginAllowed(adapter, 'https://evil.example')).toThrow(NexusError);
  });
});
