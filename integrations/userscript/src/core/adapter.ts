// Declarative adapter loading and validation (SPEC §6 Phase 1.3).
//
// The bridge serves the active adapter as YAML at runtime — a provider redesign is
// a YAML edit, never a script rebuild. This module validates the document against
// `schemas/adapter.schema.json` (a byte-identical mirror of the bridge's
// `ADAPTER_JSON_SCHEMA`) using a small built-in validator, because shipping a JSON
// Schema engine into a userscript sandbox is not worth the bytes.

import { NexusError } from './errors';
import { parseYamlSubset, type YamlValue } from './yaml';

export const CAPABILITY_VALUES = ['supported', 'partial', 'unsupported', 'not_verified'] as const;
export type Capability = (typeof CAPABILITY_VALUES)[number];

export const REQUIRED_SELECTORS = ['input', 'send', 'stop', 'reply_container', 'generating_indicator'] as const;
export const OPTIONAL_SELECTORS = [
  'keep_working_button',
  'pr_button',
  'repository_selector',
] as const;

export type SelectorName = (typeof REQUIRED_SELECTORS)[number] | (typeof OPTIONAL_SELECTORS)[number];

export interface FailureStateRule {
  selector: string;
  error: string;
  pageState?: string;
}

export interface CompletionRules {
  stable_ms: number;
  timeout_ms: number;
}

export interface AdapterCapabilities {
  streaming: Capability;
  agent_mode: Capability;
  usage_reporting: 'unsupported';
  failure_states?: FailureStateRule[];
}

export interface ProviderAdapter {
  provider: string;
  origins: string[];
  selectors: Record<SelectorName, string | undefined> & Record<(typeof REQUIRED_SELECTORS)[number], string>;
  stop_selectors: string[];
  completion: CompletionRules;
  capabilities: AdapterCapabilities;
  /** Adapter revision served by the bridge (`AdapterVersionRecord.version`). */
  version: number;
}

export class AdapterValidationError extends Error {
  readonly problems: string[];
  constructor(problems: string[]) {
    super(`Adapter failed schema validation: ${problems.join('; ')}`);
    this.name = 'AdapterValidationError';
    this.problems = problems;
  }
}

const SELECTOR_NAME_SET = new Set<string>([...REQUIRED_SELECTORS, ...OPTIONAL_SELECTORS]);
const CAPABILITY_SET = new Set<string>(CAPABILITY_VALUES);
const ROOT_KEYS = new Set(['provider', 'origins', 'selectors', 'stop_selectors', 'completion', 'capabilities']);
const CAPABILITY_KEYS = new Set(['streaming', 'agent_mode', 'usage_reporting']);

function isMapping(value: YamlValue | undefined): value is { [key: string]: YamlValue } {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * Validate a parsed adapter document. Mirrors the JSON Schema in
 * `schemas/adapter.schema.json`: same required fields, same additionalProperties
 * rules, same enums, same minimums. Returns the typed adapter or throws.
 */
export function validateAdapterDocument(
  document: YamlValue,
  version = 1,
): ProviderAdapter {
  const problems: string[] = [];
  if (!isMapping(document)) {
    throw new AdapterValidationError(['root must be a mapping']);
  }

  for (const key of Object.keys(document)) {
    if (!ROOT_KEYS.has(key)) problems.push(`unexpected root property "${key}"`);
  }

  const provider = document.provider;
  if (typeof provider !== 'string' || provider.trim() === '') {
    problems.push('provider must be a non-empty string');
  }

  let origins: string[] = [];
  if (document.origins !== undefined) {
    if (!Array.isArray(document.origins)) {
      problems.push('origins must be an array of strings');
    } else {
      for (const origin of document.origins) {
        if (typeof origin !== 'string' || origin.trim() === '') {
          problems.push('origins must contain non-empty strings');
          break;
        }
      }
      origins = document.origins.filter((origin): origin is string => typeof origin === 'string');
    }
  }

  const selectors: Record<string, string | undefined> = {};
  if (!isMapping(document.selectors)) {
    problems.push('selectors must be a mapping');
  } else {
    for (const key of Object.keys(document.selectors)) {
      if (!SELECTOR_NAME_SET.has(key)) problems.push(`unexpected selector "${key}"`);
    }
    for (const name of REQUIRED_SELECTORS) {
      const value = document.selectors[name];
      if (typeof value !== 'string' || value.trim() === '') {
        problems.push(`selectors.${name} must be a non-empty string`);
      } else {
        selectors[name] = value;
      }
    }
    for (const name of OPTIONAL_SELECTORS) {
      const value = document.selectors[name];
      if (value === undefined) continue;
      if (typeof value !== 'string') {
        problems.push(`selectors.${name} must be a string when present`);
        continue;
      }
      if (value.trim() !== '') selectors[name] = value;
    }
  }

  let stopSelectors: string[] = [];
  if (!Array.isArray(document.stop_selectors) || document.stop_selectors.length === 0) {
    problems.push('stop_selectors must be a non-empty array');
  } else {
    for (const entry of document.stop_selectors) {
      if (typeof entry !== 'string' || entry.trim() === '') {
        problems.push('stop_selectors must contain non-empty strings');
        break;
      }
    }
    stopSelectors = document.stop_selectors.filter((entry): entry is string => typeof entry === 'string');
  }

  let completion: CompletionRules = { stable_ms: 250, timeout_ms: 30000 };
  if (!isMapping(document.completion)) {
    problems.push('completion must be a mapping');
  } else {
    const stable = document.completion.stable_ms;
    const timeout = document.completion.timeout_ms;
    if (typeof stable !== 'number' || !Number.isInteger(stable) || stable < 50) {
      problems.push('completion.stable_ms must be an integer >= 50');
    }
    if (typeof timeout !== 'number' || !Number.isInteger(timeout) || timeout < 500) {
      problems.push('completion.timeout_ms must be an integer >= 500');
    }
    if (typeof stable === 'number' && typeof timeout === 'number') {
      completion = { stable_ms: stable, timeout_ms: timeout };
    }
  }

  let capabilities: AdapterCapabilities = {
    streaming: 'unsupported',
    agent_mode: 'unsupported',
    usage_reporting: 'unsupported',
  };
  if (!isMapping(document.capabilities)) {
    problems.push('capabilities must be a mapping');
  } else {
    for (const key of Object.keys(document.capabilities)) {
      if (!CAPABILITY_KEYS.has(key) && key !== 'failure_states' && key.startsWith('failure_')) {
        problems.push(`unexpected capability "${key}"`);
      }
    }
    for (const key of ['streaming', 'agent_mode'] as const) {
      const value = document.capabilities[key];
      if (typeof value !== 'string' || !CAPABILITY_SET.has(value)) {
        problems.push(`capabilities.${key} must be one of ${CAPABILITY_VALUES.join(', ')}`);
      }
    }
    if (document.capabilities.usage_reporting !== 'unsupported') {
      problems.push('capabilities.usage_reporting must be "unsupported"');
    }
    const failureStates = parseFailureStates(document.capabilities.failure_states, problems);
    capabilities = {
      streaming: (document.capabilities.streaming as Capability) ?? 'unsupported',
      agent_mode: (document.capabilities.agent_mode as Capability) ?? 'unsupported',
      usage_reporting: 'unsupported',
      ...(failureStates.length > 0 ? { failure_states: failureStates } : {}),
    };
  }

  if (problems.length > 0) throw new AdapterValidationError(problems);

  return {
    provider: provider as string,
    origins,
    selectors: selectors as ProviderAdapter['selectors'],
    stop_selectors: stopSelectors,
    completion,
    capabilities,
    version,
  };
}

function parseFailureStates(value: YamlValue | undefined, problems: string[]): FailureStateRule[] {
  if (value === undefined) return [];
  if (!Array.isArray(value)) {
    problems.push('capabilities.failure_states must be an array');
    return [];
  }
  const rules: FailureStateRule[] = [];
  for (const [index, entry] of value.entries()) {
    if (!isMapping(entry)) {
      problems.push(`capabilities.failure_states[${index}] must be a mapping`);
      continue;
    }
    const { selector, error, page_state: pageState } = entry;
    if (typeof selector !== 'string' || selector.trim() === '') {
      problems.push(`capabilities.failure_states[${index}].selector must be a non-empty string`);
      continue;
    }
    if (typeof error !== 'string' || !ERROR_KINDS.has(error)) {
      problems.push(`capabilities.failure_states[${index}].error must be a known error code`);
      continue;
    }
    if (pageState !== undefined && typeof pageState !== 'string') {
      problems.push(`capabilities.failure_states[${index}].page_state must be a string`);
      continue;
    }
    rules.push({
      selector,
      error,
      ...(typeof pageState === 'string' ? { pageState } : {}),
    });
  }
  return rules;
}

const ERROR_KINDS = new Set<string>([
  'SELECTOR_NOT_FOUND',
  'SEND_FAILED',
  'GENERATION_TIMEOUT',
  'SESSION_EXPIRED',
  'RATE_LIMITED',
  'USER_ACTION_REQUIRED',
  'TOOL_CALL_LIMIT',
  'UNCERTAIN_SUBMISSION',
]);

/** Parse an adapter YAML string and validate it. */
export function loadAdapterFromYaml(yamlSource: string, version = 1): ProviderAdapter {
  return validateAdapterDocument(parseYamlSubset(yamlSource), version);
}

/** Parse a bridge `get_adapter` response (`{provider, version, yaml}`) and validate it. */
export function loadAdapterFromBridgePayload(payload: unknown): ProviderAdapter {
  if (typeof payload !== 'object' || payload === null) {
    throw new AdapterValidationError(['bridge payload must be an object']);
  }
  const record = payload as Record<string, unknown>;
  const yamlSource = record.yaml ?? record.adapter_yaml ?? record.yaml_content;
  if (typeof yamlSource !== 'string') {
    throw new AdapterValidationError(['bridge payload must carry the adapter YAML in "yaml"']);
  }
  const version = typeof record.version === 'number' ? record.version : 1;
  const adapter = loadAdapterFromYaml(yamlSource, version);
  if (typeof record.provider === 'string' && record.provider !== adapter.provider) {
    throw new AdapterValidationError([
      `bridge payload provider "${record.provider}" does not match adapter provider "${adapter.provider}"`,
    ]);
  }
  return adapter;
}

/**
 * Prove every selector an adapter declares still resolves in the live page — the
 * Connection Manager's "selector test" step (SPEC §6 Phase 1.7).
 *
 * This deliberately tests *presence*, not visibility: a provider keeps its spinner
 * and its banners in the DOM and hides them until they are needed, so an adapter is
 * healthy when its selectors exist. Visibility matters for state decisions, which is
 * why `dom.ts` keeps that as a separate question.
 */
export function runSelectorTest(
  adapter: ProviderAdapter,
  root: ParentNode = document,
): { ok: boolean; results: Record<string, boolean> } {
  const results: Record<string, boolean> = {};
  for (const [name, selector] of Object.entries(adapter.selectors)) {
    if (!selector) continue;
    results[name] = root.querySelector(selector) !== null;
  }
  const ok = REQUIRED_SELECTORS.every((name) => results[name] === true);
  return { ok, results };
}

/** Throw `SELECTOR_NOT_FOUND` (naming, not quoting, the selector) when one is missing. */
export function assertSelectorsPresent(
  adapter: ProviderAdapter,
  names: readonly SelectorName[],
  root: ParentNode = document,
  requestId: string | null = null,
): void {
  for (const name of names) {
    const selector = adapter.selectors[name];
    if (!selector) continue;
    if (root.querySelector(selector) === null) {
      throw new NexusError('SELECTOR_NOT_FOUND', {
        detail: `required selector "${name}" is missing in ${adapter.provider} v${adapter.version}`,
        selector: name,
        requestId,
      });
    }
  }
}

/**
 * Reject an origin that is not on the adapter's allow-list. The bridge is the
 * authority (it 4403s unknown origins); this is the page-side half of the same
 * check so the script never acts on a page it was not meant for.
 */
export function assertOriginAllowed(adapter: ProviderAdapter, origin: string): void {
  if (adapter.origins.length === 0) return;
  const normalised = origin.replace(/\/$/, '');
  const allowed = adapter.origins.some((candidate) => candidate.replace(/\/$/, '') === normalised);
  if (!allowed) {
    throw new NexusError('SELECTOR_NOT_FOUND', {
      detail: `origin ${origin} is not on the ${adapter.provider} adapter allow-list`,
    });
  }
}
