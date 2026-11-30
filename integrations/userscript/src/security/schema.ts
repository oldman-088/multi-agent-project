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
  | 'AGENT_COMMAND'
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

/**
 * An agent-mode command from the bridge (SPEC §6 Phase 1.3, §4.4).
 *
 * `command` is one of the nine names in `core/agent-commands.ts`; an unknown name
 * is answered with a typed error rather than dropped, so the bridge never waits
 * for a result that will not come.
 */
export interface AgentCommandFrame {
  type: 'AGENT_COMMAND';
  command_id: string;
  command: string;
  arguments?: Record<string, string>;
  request_id?: string;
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
  | AgentCommandFrame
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

/** Longest argument name an agent command may carry. */
const MAX_COMMAND_ARGUMENTS = 16;
/** Longest value a non-prompt argument may carry. */
const MAX_COMMAND_ARGUMENT_CHARS = 2_000;
/** Argument names are snake_case identifiers, so nothing exotic reaches the page. */
const COMMAND_ARGUMENT_NAME = /^[a-z][a-z0-9_]{0,63}$/;

/**
 * Per-argument length ceilings.
 *
 * The known arguments reuse the bounds the rest of the protocol already uses for
 * the same fields, so an agent command can never carry a longer id than a
 * `SEND_MESSAGE` frame.
 */
const COMMAND_ARGUMENT_LIMITS: Record<string, number> = {
  prompt: MAX_PROMPT_CHARS,
  request_id: 128,
  idempotency_key: 256,
  repo: 400,
};

/**
 * Validate the `arguments` of an agent command.
 *
 * The bridge is untrusted input (AGENTS.md §5): names must be identifiers, values
 * must be strings, and every value is bounded. Unknown names are kept (the
 * command decides what to read) but they can never carry more than the bound.
 */
export function validateCommandArguments(raw: unknown): Record<string, string> {
  if (raw === undefined || raw === null) return {};
  if (!isRecord(raw)) throw new FrameValidationError('"arguments" must be an object');
  const keys = Object.keys(raw);
  if (keys.length > MAX_COMMAND_ARGUMENTS) {
    throw new FrameValidationError('"arguments" carries too many keys');
  }
  const result: Record<string, string> = {};
  for (const key of keys) {
    if (!COMMAND_ARGUMENT_NAME.test(key)) {
      throw new FrameValidationError(`"arguments.${key}" is not a valid argument name`);
    }
    const value = raw[key];
    if (typeof value !== 'string') {
      throw new FrameValidationError(`"arguments.${key}" must be a string`);
    }
    const max = COMMAND_ARGUMENT_LIMITS[key] ?? MAX_COMMAND_ARGUMENT_CHARS;
    result[key] = value.length > max ? value.slice(0, max) : value;
  }
  return result;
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
    case 'AGENT_COMMAND': {
      const commandId = requireString(raw, 'command_id', { max: 128 });
      const command = requireString(raw, 'command', { max: 64 });
      const args = validateCommandArguments(raw.arguments);
      return {
        type: 'AGENT_COMMAND',
        command_id: commandId,
        command,
        ...(Object.keys(args).length > 0 ? { arguments: args } : {}),
        ...(typeof raw.request_id === 'string' ? { request_id: raw.request_id.slice(0, 128) } : {}),
      };
    }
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
