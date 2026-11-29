// Loopback bridge URL and origin validation (SPEC §3.1, §3.2, §6 Phase 1.4).
//
// Two independent rules are enforced here, and both must hold before a socket is
// opened:
//
//   1. the WebSocket endpoint must be loopback on an explicitly documented port
//      (`ws://127.0.0.1:8765/ws/bridge` by default) — never a remote host, never
//      TLS-downgraded, never an arbitrary port smuggled in through storage;
//   2. the page origin must match the origin the socket will present, because the
//      bridge compares the handshake `Origin` header with the first HEARTBEAT
//      frame's `origin` field and closes 4403 on a mismatch.

export const DEFAULT_BRIDGE_URL = 'ws://127.0.0.1:8765/ws/bridge';
export const DEFAULT_BRIDGE_PORT = 8765;
export const BRIDGE_PATH = '/ws/bridge';
export const LOOPBACK_HOSTS = ['127.0.0.1'] as const;

export class OriginPolicyError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'OriginPolicyError';
  }
}

/**
 * Validate and normalise a bridge WebSocket URL.
 *
 * Only `ws://127.0.0.1:<port>/ws/bridge` is accepted. `localhost` is rejected on
 * purpose: the bridge binds `127.0.0.1` explicitly (`validate_loopback_bind`), and
 * `localhost` may resolve to `::1` or to something else entirely depending on the
 * user's hosts file.
 */
export function validateBridgeUrl(raw: string): string {
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    throw new OriginPolicyError(`Bridge URL is not a valid URL: ${raw}`);
  }
  if (url.protocol !== 'ws:') {
    throw new OriginPolicyError(`Bridge URL must use ws:// (loopback only), got ${url.protocol}`);
  }
  if (!LOCAL_HOST_NAMES.has(url.hostname)) {
    throw new OriginPolicyError(
      `Bridge URL must point at 127.0.0.1, got ${url.hostname}`,
    );
  }
  if (url.pathname !== BRIDGE_PATH) {
    throw new OriginPolicyError(`Bridge URL must target ${BRIDGE_PATH}, got ${url.pathname}`);
  }
  const port = url.port === '' ? DEFAULT_BRIDGE_PORT : Number.parseInt(url.port, 10);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new OriginPolicyError(`Bridge URL port is invalid: ${url.port}`);
  }
  return `ws://127.0.0.1:${port}${BRIDGE_PATH}`;
}

const LOCAL_HOST_NAMES = new Set(['127.0.0.1']);

/** The page origin a socket opened here will present. */
export function pageOrigin(location: Location = window.location): string {
  if (!location.origin || location.origin === 'null') {
    throw new OriginPolicyError('Page origin is opaque; refusing to open a bridge socket');
  }
  return location.origin;
}

/**
 * Check that the page origin is allowed by the adapter, and that the bridge URL is
 * loopback. Returns the normalised bridge URL. Throws `OriginPolicyError` when
 * either rule fails, so the caller never even constructs a `WebSocket`.
 */
export function assertBridgePolicy(bridgeUrl: string, allowedOrigins: readonly string[]): string {
  const normalised = validateBridgeUrl(bridgeUrl);
  const origin = pageOrigin();
  if (allowedOrigins.length > 0) {
    const allowed = allowedOrigins.some(
      (candidate) => candidate.replace(/\/$/, '') === origin.replace(/\/$/, ''),
    );
    if (!allowed) {
      throw new OriginPolicyError(
        `Page origin ${origin} is not on the adapter allow-list (${allowedOrigins.join(', ')})`,
      );
    }
  }
  return normalised;
}

/**
 * Reject a frame whose `origin` field disagrees with the page. The bridge does the
 * same check on the first HEARTBEAT (closing 4403); doing it here too means a
 * compromised or misconfigured socket cannot make the page act on foreign data.
 */
export function assertFrameOrigin(frameOrigin: unknown, origin: string = pageOrigin()): void {
  if (typeof frameOrigin !== 'string') {
    throw new OriginPolicyError('Frame is missing its origin field');
  }
  if (frameOrigin.replace(/\/$/, '') !== origin.replace(/\/$/, '')) {
    throw new OriginPolicyError(
      `Frame origin ${frameOrigin} does not match page origin ${origin}`,
    );
  }
}
