// Userscript entry point.
//
// Wires the modules together and starts the connection. Everything above this file
// is pure and injectable; this file is the only place that reads `window`, browser
// storage, and the Tampermonkey `GM_*` shims.
//
// Configuration (all optional, all local):
//   nexus_bridge_url      ws://127.0.0.1:8765/ws/bridge   (loopback only)
//   nexus_device_id       paired device id from the Connection Manager wizard
//   nexus_device_token    paired device credential
//   nexus_provider        adapter to request from the bridge (default: mock)
//   nexus_adapter_yaml    last adapter document the bridge served (offline cache)
//
// Nothing else is persisted, and no prompt, response, cookie, or credential is ever
// written to storage by this script (SPEC §3.1, §3.2).

import {
  DEFAULT_BRIDGE_URL,
} from './security/origin';
import { assertBridgePolicy } from './security/origin';
import { loadAdapterFromYaml } from './core/adapter';
import type { ProviderAdapter } from './core/adapter';
import { BridgeClient } from './core/bridge-client';
import type { SocketFactory } from './core/bridge-client';
import { AgentCommandExecutor } from './core/agent-commands';
import { ConnectionSupervisor } from './core/connection';
import type { ConnectionStatus } from './core/connection';
import { NexusError } from './core/errors';
import { Logger } from './core/logger';
import type { LogLevel } from './core/logger';
import { MessageHandler } from './core/message-handler';
import { PageStateReporter } from './core/page-state';
import { RequestManager } from './core/request-manager';
import type { NormalizedResponse } from './core/normalizer';
import { outboundFrame } from './security/schema';

export const USERSCRIPT_VERSION = '1.0.0';
export const STORAGE_KEYS = {
  bridgeUrl: 'nexus_bridge_url',
  deviceId: 'nexus_device_id',
  deviceToken: 'nexus_device_token',
  provider: 'nexus_provider',
  adapterYaml: 'nexus_adapter_yaml',
} as const;

/** Replaced by `src/build.mjs` with the validated YAML from `adapters/*.yaml`. */
declare const __NEXUS_EMBEDDED_ADAPTERS__: Record<string, string> | undefined;

export interface RuntimeStorage {
  get(key: string, fallback: string): string;
  set(key: string, value: string): void;
}

/**
 * Tampermonkey values win; `localStorage` is the fallback used by the dev harness
 * and by the jsdom tests. Both are wrapped: a storage that throws (Safari private
 * mode, disabled site data) must not take the script down.
 */
export function createStorage(scope: Storage | null = safeLocalStorage()): RuntimeStorage {
  const gm = typeof GM_getValue === 'function' ? GM_getValue : null;
  const gmSet = typeof GM_setValue === 'function' ? GM_setValue : null;
  return {
    get(key, fallback) {
      try {
        if (gm) {
          const value = gm<string>(key, fallback);
          return typeof value === 'string' ? value : fallback;
        }
        const stored = scope?.getItem(key);
        return stored ?? fallback;
      } catch {
        return fallback;
      }
    },
    set(key, value) {
      try {
        if (gmSet) gmSet(key, value);
        else scope?.setItem(key, value);
      } catch {
        /* storage refused; the value simply is not persisted */
      }
    },
  };
}

function safeLocalStorage(): Storage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage;
  } catch {
    return null;
  }
}

/** Embedded adapters, or the offline cache, or nothing (the bridge will send one). */
export function resolveBootAdapter(
  provider: string,
  cachedYaml: string | undefined,
): ProviderAdapter | null {
  const candidates: string[] = [];
  if (cachedYaml) candidates.push(cachedYaml);
  const embedded =
    typeof __NEXUS_EMBEDDED_ADAPTERS__ !== 'undefined' ? __NEXUS_EMBEDDED_ADAPTERS__ : undefined;
  const builtIn = embedded?.[provider];
  if (builtIn) candidates.push(builtIn);
  for (const yaml of candidates) {
    try {
      return loadAdapterFromYaml(yaml);
    } catch {
      /* a bad cache entry is not fatal: try the next candidate */
    }
  }
  return null;
}

export interface RuntimeOptions {
  storage?: RuntimeStorage;
  socketFactory?: SocketFactory;
  root?: ParentNode;
  location?: Pick<Location, 'href' | 'origin'>;
  logger?: Logger;
  logLevel?: LogLevel;
  /** Called on every connection status change (the Connection Manager badge). */
  onStatus?: (status: ConnectionStatus, detail?: string) => void;
  connectionId?: string;
  /** Injectable delay for the reconnect loop, used by tests. */
  delay?: (ms: number) => Promise<void>;
  /** When false the supervisor is constructed but not started. */
  autostart?: boolean;
}

export interface UserscriptRuntime {
  adapter: ProviderAdapter | null;
  client: BridgeClient | null;
  requests: RequestManager | null;
  handler: MessageHandler | null;
  supervisor: ConnectionSupervisor | null;
  commands: AgentCommandExecutor | null;
  logger: Logger;
  status: () => ConnectionStatus | 'unconfigured';
  stop: () => void;
}

/**
 * Build (and unless `autostart` is false, start) the runtime.
 *
 * Returns a fully-formed runtime even when the page is not configured yet, so the
 * boot path can log *why* it did nothing instead of failing silently.
 */
export function createRuntime(options: RuntimeOptions = {}): UserscriptRuntime {
  const logger = options.logger ?? new Logger({ level: options.logLevel ?? 'info' });
  const storage = options.storage ?? createStorage();
  const identity = {
    deviceId: storage.get(STORAGE_KEYS.deviceId, ''),
    deviceToken: storage.get(STORAGE_KEYS.deviceToken, ''),
  };

  const unconfigured = (detail: string): UserscriptRuntime => {
    logger.warn('userscript.not_configured', { detail });
    return {
      adapter: null,
      client: null,
      requests: null,
      handler: null,
      supervisor: null,
      commands: null,
      logger,
      status: () => 'unconfigured',
      stop: () => undefined,
    };
  };

  if (!identity.deviceId || !identity.deviceToken) {
    return unconfigured('no paired device: run the Connection Manager pairing wizard');
  }

  const provider = storage.get(STORAGE_KEYS.provider, 'mock');
  const adapter = resolveBootAdapter(provider, storage.get(STORAGE_KEYS.adapterYaml, ''));
  if (!adapter) {
    return unconfigured('no usable adapter document for provider ' + provider);
  }

  let bridgeUrl: string;
  try {
    bridgeUrl = assertBridgePolicy(storage.get(STORAGE_KEYS.bridgeUrl, DEFAULT_BRIDGE_URL), adapter.origins);
  } catch (error) {
    return unconfigured(error instanceof Error ? error.message : String(error));
  }

  let currentAdapter = adapter;
  const getAdapter = (): ProviderAdapter => currentAdapter;
  const setAdapter = (next: ProviderAdapter): void => {
    currentAdapter = next;
    pageState.setAdapter(next);
    storage.set(STORAGE_KEYS.adapterYaml, JSON.stringify({ provider: next.provider }));
  };

  const pageState = new PageStateReporter({
    getAdapter,
    root: options.root,
    location: options.location,
  });

  // The response sink is installed after the handler exists (it sends through the
  // client); nothing can arrive before the supervisor starts, so this is safe.
  let respond: (response: NormalizedResponse) => void = () => undefined;
  const requests = new RequestManager({
    getAdapter,
    logger,
    root: options.root,
    connectionId: options.connectionId,
    onResponse: (response) => respond(response),
  });

  const client = new BridgeClient({
    bridgeUrl,
    identity: {
      deviceId: identity.deviceId,
      deviceToken: identity.deviceToken,
      userscriptVersion: USERSCRIPT_VERSION,
      origin: options.location?.origin ?? window.location.origin,
      state: pageState.bridgeState(),
    },
    logger,
    socketFactory: options.socketFactory,
  });

  // The agent-mode executor drives the provider's agent UI (keep working, create
  // PR, select repository, stop) through the adapter's declared selectors.
  const commands = new AgentCommandExecutor({
    getAdapter,
    requests,
    pageState,
    root: options.root,
  });

  const handler = new MessageHandler({
    client,
    requests,
    pageState,
    logger,
    getAdapter,
    setAdapter,
    commands,
  });

  respond = (response) => {
    handler.sendResponse(response);
    // A selector failure is both a failed request and an adapter-health signal.
    if (response.error?.code === 'SELECTOR_NOT_FOUND') {
      handler.reportAdapterBrokenForRequest(
        new NexusError('SELECTOR_NOT_FOUND', {
          detail: response.error.message,
          requestId: response.request_id,
        }),
      );
    }
  };
  requests.bind({
    onStream: (delta, fullText, record) => handler.sendDelta(delta, fullText, record),
    onPhase: () => {
      handler.publishPageState();
    },
  });

  const supervisor = new ConnectionSupervisor({
    client,
    handler,
    requests,
    logger,
    onOpen: () => {
      client.send(outboundFrame('GET_ADAPTER', { provider }));
    },
    onStatus: (status, detail) => {
      options.onStatus?.(status, detail);
      pageState.setBridgeStatus(status);
    },
    delay: options.delay,
  });

  // A tab restored from the back/forward cache lost its socket and its generation:
  // everything in flight is uncertain, never resubmitted (SPEC §6 Phase 1 tests).
  window.addEventListener?.('pageshow', (event: PageTransitionEvent) => {
    if (!event.persisted) return;
    // The document was frozen in the bfcache, so the socket and any generation in
    // progress are gone. The manager reports the uncertainty through its own
    // response sink (exactly once), then a fresh connection is opened.
    requests.onPageRestored();
    supervisor.restore();
  });

  if (options.autostart !== false) supervisor.start();

  return {
    adapter: currentAdapter,
    client,
    requests,
    handler,
    supervisor,
    commands,
    logger,
    status: () => supervisor.currentStatus,
    stop: () => supervisor.stop(),
  };
}

/** Tampermonkey entry point. Never throws into the host page. */
export function boot(): UserscriptRuntime | null {
  try {
    const runtime = createRuntime();
    if (runtime.supervisor === null) {
      runtime.logger.warn('userscript.boot_skipped', {});
    }
    return runtime;
  } catch (error) {
    const typed = error instanceof NexusError ? error : null;
    // Last resort: never let a boot failure break the provider page.
    // eslint-disable-next-line no-console
    console.warn('[nexus-userscript] boot failed', typed?.code ?? error);
    return null;
  }
}

declare global {
  interface Window {
    NexusUserscript?: {
      version: string;
      createRuntime: typeof createRuntime;
      boot: typeof boot;
    };
  }
  const GM_getValue: undefined | (<T>(key: string, fallback: T) => T);
  const GM_setValue: undefined | (<T>(key: string, value: T) => void);
}

if (typeof window !== 'undefined') {
  window.NexusUserscript = { version: USERSCRIPT_VERSION, createRuntime, boot };
}

// Auto-start unless a test harness opts out (the bundle is what real users run).
const noAutoStart =
  typeof globalThis !== 'undefined' &&
  (globalThis as { __NEXUS_USERSCRIPT_NO_AUTOSTART__?: boolean })
    .__NEXUS_USERSCRIPT_NO_AUTOSTART__ === true;

if (!noAutoStart && typeof document !== 'undefined') {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => boot(), { once: true });
  } else {
    boot();
  }
}
