// Wire-frame validation for everything the bridge may send (SPEC §6 Phase 1.4).
//
// The userscript treats every inbound frame as untrusted data (AGENTS.md §5): the
// shape is checked, unknown `type` values are ignored instead of dispatched, string
// fields are length-bounded, and nothing is ever written to the DOM from a frame
// without going through the adapter selectors.

export const PROTOCOL_VERSION = '1.0';
export const MAX_PROMPT_CHARS = 120_000;
export const MAX_RESPONSE_CHARS = 200_000;

export type InboundFrameType =
  | 'HEARTBEAT_ACK'
  | 'PAIRING_RESULT'
  | 'SEND_MESSAGE'
  | 'CANCEL'
  | 'ADAPTER'
  | 'ERROR';

export interface HeartbeatAckFrame {
  type: 'HEARTBEAT_ACK';
  session_token?: string;
  protocol_version?: string;
  server_time?: number;
}

export interface PairingResultFrame {
  type: 'PAIRING_RESULT';
  ok: boolean;
  device_id?: string;
  device_token?: string;
  reason?: string;
}

export interface SendMessageFrame {
  type: 'SEND_MESSAGE';
  request_id: string;
  prompt: string;
  idempotency_key: string;
  selector?: string;
}

export interface CancelFrame {
  type: 'CANCEL';
  request_id: string;
}

export interface AdapterFrame {
  type: 'ADAPTER';
  provider: string;
  version?: number;
  yaml: string;
}

export interface ErrorFrame {
  type: 'ERROR';
  code: string;
  request_id?: string | null;
}

export type InboundFrame =
  | HeartbeatAckFrame
  | PairingResultFrame
  | SendMessageFrame
  | CancelFrame
  | AdapterFrame
  | ErrorFrame;

export class FrameValidationError extends Error {
  readonly reason: string;
  constructor(reason: string) {
    super(`Invalid bridge frame: ${reason}`);
    this.name = 'FrameValidationError';
    this.reason = reason;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function requireString(
  record: Record<string, unknown>,
  field: string,
  { max, allowEmpty = false }: { max: number; allowEmpty?: boolean },
): string {
  const value = record[field];
  if (typeof value !== 'string') throw new FrameValidationError(`"${field}" must be a string`);
  if (!allowEmpty && value.length === 0) throw new FrameValidationError(`"${field}" is empty`);
  if (value.length > max) throw new FrameValidationError(`"${field}" exceeds ${max} characters`);
  return value;
}

/**
 * Validate one inbound frame. Throws `FrameValidationError` for a malformed frame
 * of a known type; returns `null` for a type this version does not implement (the
 * bridge is allowed to add frames, the script ignores what it cannot act on).
 */
export function validateInboundFrame(raw: unknown): InboundFrame | null {
  if (typeof raw === 'string') {
    try {
      return validateInboundFrame(JSON.parse(raw));
    } catch (error) {
      if (error instanceof FrameValidationError) throw error;
      throw new FrameValidationError('frame is not valid JSON');
    }
  }
  if (!isRecord(raw)) throw new FrameValidationError('frame must be a JSON object');

  if (raw.protocol_version !== undefined && raw.protocol_version !== PROTOCOL_VERSION) {
    throw new FrameValidationError(`unsupported protocol_version ${String(raw.protocol_version)}`);
  }

  const type = raw.type;
  if (typeof type !== 'string') throw new FrameValidationError('"type" must be a string');

  switch (type) {
    case 'HEARTBEAT_ACK':
      return {
        type: 'HEARTBEAT_ACK',
        ...(typeof raw.session_token === 'string'
          ? { session_token: raw.session_token.slice(0, 200) }
          : {}),
        ...(typeof raw.protocol_version === 'string' ? { protocol_version: raw.protocol_version } : {}),
        ...(typeof raw.server_time === 'number' ? { server_time: raw.server_time } : {}),
      };
    case 'PAIRING_RESULT':
      return {
        type: 'PAIRING_RESULT',
        ok: raw.ok === true,
        ...(typeof raw.device_id === 'string' ? { device_id: raw.device_id.slice(0, 200) } : {}),
        ...(typeof raw.device_token === 'string'
          ? { device_token: raw.device_token.slice(0, 400) }
          : {}),
        ...(typeof raw.reason === 'string' ? { reason: raw.reason.slice(0, 300) } : {}),
      };
    case 'SEND_MESSAGE':
      return {
        type: 'SEND_MESSAGE',
        request_id: requireString(raw, 'request_id', { max: 128 }),
        prompt: requireString(raw, 'prompt', { max: MAX_PROMPT_CHARS }),
        idempotency_key: requireString(raw, 'idempotency_key', { max: 256 }),
        ...(typeof raw.selector === 'string' ? { selector: raw.selector.slice(0, 400) } : {}),
      };
    case 'CANCEL':
      return {
        type: 'CANCEL',
        request_id: requireString(raw, 'request_id', { max: 128 }),
      };
    case 'ADAPTER':
      return {
        type: 'ADAPTER',
        provider: requireString(raw, 'provider', { max: 120 }),
        ...(typeof raw.version === 'number' ? { version: raw.version } : {}),
        yaml: requireString(raw, 'yaml', { max: 64_000 }),
      };
    case 'ERROR':
      return {
        type: 'ERROR',
        code: requireString(raw, 'code', { max: 80 }),
        ...(raw.request_id === null || typeof raw.request_id === 'string'
          ? { request_id: (raw.request_id as string | null)?.slice(0, 128) ?? null }
          : {}),
      };
    default:
      return null;
  }
}

/** Frames the userscript sends. Every one carries the protocol version. */
export interface OutboundWire {
  protocol_version: string;
  type: string;
  [key: string]: unknown;
}

export function outboundFrame(type: string, fields: Record<string, unknown> = {}): OutboundWire {
  return { protocol_version: PROTOCOL_VERSION, type, ...fields };
}

/** Bound every string in a payload so a runaway page cannot blow the socket. */
export function bounded(text: string, max: number): string {
  return text.length > max ? text.slice(0, max) : text;
}
