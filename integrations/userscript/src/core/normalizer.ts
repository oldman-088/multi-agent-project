// Response normalizer (SPEC §6 Phase 1.5).
//
// Converts whatever a provider page produced into the one shape the bridge and the
// backend already speak — `NormalizedBridgeResponse` in
// integrations/browser_bridge/protocol.py — so a new provider never needs a new
// backend code path.
//
// Two rules from the spec shape the code below:
//   - `usage` is always `null` for browser sessions (SPEC §3.3: never invent usage);
//   - chain-of-thought blocks some providers emit (`<think…>…</think>`) are stripped
//     from `content` rather than stored, because the bridge must not persist model
//     reasoning the owner did not ask for.

import { bounded, MAX_RESPONSE_CHARS } from '../security/schema';
import type { ErrorCode } from './errors';

export type NormalizedStatus = 'completed' | 'failed' | 'cancelled' | 'uncertain';

export interface NormalizedResponse {
  request_id: string;
  idempotency_key: string;
  connection_id: string;
  kind: 'browser_session';
  provider_instance: string;
  status: NormalizedStatus;
  content: string;
  attachments: never[];
  usage: null;
  error: { code: string; message: string } | null;
  duration_ms: number;
}

export interface NormalizeInput {
  requestId: string;
  idempotencyKey: string;
  connectionId: string;
  provider: string;
  status: NormalizedStatus;
  /** Raw page text; it is cleaned and bounded here. */
  content?: string;
  error?: { code: ErrorCode | string; message: string } | null;
  durationMs: number;
}

/** Remove provider reasoning blocks and normalise whitespace at the edges. */
export function stripReasoning(text: string): string {
  return text
    .replace(/<think(?:ing)?>[\s\S]*?<\/think(?:ing)?>/gi, '')
    .replace(/<\|reasoning_start\|>[\s\S]*?<\|reasoning_end\|>/gi, '')
    .trim();
}

/** Collapse trailing whitespace runs that providers leave behind while streaming. */
export function normalizeWhitespace(text: string): string {
  return text
    .replace(/\r\n?/g, '\n')
    .replace(/[ \t]+$/gm, '')
    .replace(/\n{4,}/g, '\n\n\n')
    .trim();
}

export function normalizeResponse(input: NormalizeInput): NormalizedResponse {
  const cleaned = normalizeWhitespace(stripReasoning(input.content ?? ''));
  const content = bounded(cleaned, MAX_RESPONSE_CHARS);
  return {
    request_id: input.requestId,
    idempotency_key: input.idempotencyKey,
    connection_id: input.connectionId,
    kind: 'browser_session',
    provider_instance: input.provider,
    status: input.status,
    content: input.status === 'completed' ? content : '',
    attachments: [],
    usage: null,
    error: input.error
      ? { code: String(input.error.code), message: bounded(input.error.message, 300) }
      : null,
    duration_ms: Math.max(0, Math.round(input.durationMs)),
  };
}

/** Shape check for everything the normalizer emits. Throws on drift. */
export function assertNormalizedShape(response: NormalizedResponse): void {
  const missing: string[] = [];
  for (const field of [
    'request_id',
    'idempotency_key',
    'connection_id',
    'kind',
    'provider_instance',
    'status',
    'content',
    'duration_ms',
  ] as const) {
    if (response[field] === undefined || response[field] === null) missing.push(field);
  }
  if (missing.length > 0) {
    throw new Error(`Normalized response is missing: ${missing.join(', ')}`);
  }
  if (response.kind !== 'browser_session') throw new Error('kind must be browser_session');
  if (response.usage !== null) throw new Error('usage must be null for browser sessions');
  if (response.content.length > MAX_RESPONSE_CHARS) {
    throw new Error(`content exceeds ${MAX_RESPONSE_CHARS} characters`);
  }
}
