// Security boundary tests (SPEC §3.1, §3.2, §6 Phase 1.4).
//
// These are the tests that must never be allowed to go green by accident: loopback
// enforcement, origin matching, frame validation, and log redaction.

import { describe, expect, it } from 'vitest';
import {
  BRIDGE_PATH,
  DEFAULT_BRIDGE_URL,
  OriginPolicyError,
  assertBridgePolicy,
  assertFrameOrigin,
  pageOrigin,
  validateBridgeUrl,
} from '../src/security/origin';
import {
  FrameValidationError,
  MAX_PROMPT_CHARS,
  PROTOCOL_VERSION,
  bounded,
  outboundFrame,
  validateInboundFrame,
} from '../src/security/schema';
import { REDACTED, describeText, redactText } from '../src/core/logger';

describe('bridge URL policy', () => {
  it('accepts the documented loopback endpoint', () => {
    expect(validateBridgeUrl(DEFAULT_BRIDGE_URL)).toBe(`${DEFAULT_BRIDGE_URL}`);
    expect(validateBridgeUrl('ws://127.0.0.1:8765/ws/bridge')).toBe('ws://127.0.0.1:8765/ws/bridge');
    expect(validateBridgeUrl('ws://127.0.0.1:9000/ws/bridge')).toBe('ws://127.0.0.1:9000/ws/bridge');
  });

  it('defaults the port to 8765 when the URL omits it', () => {
    expect(validateBridgeUrl('ws://127.0.0.1/ws/bridge')).toBe('ws://127.0.0.1:8765/ws/bridge');
  });

  it.each([
    'wss://127.0.0.1:8765/ws/bridge',
    'ws://192.168.1.20:8765/ws/bridge',
    'ws://example.com/ws/bridge',
    'ws://localhost:8765/ws/bridge',
    'ws://127.0.0.1:8765/other',
    'http://127.0.0.1:8765/ws/bridge',
    'not a url',
  ])('refuses %s', (url) => {
    expect(() => validateBridgeUrl(url)).toThrow(OriginPolicyError);
  });

  it('uses the documented path constant', () => {
    expect(BRIDGE_PATH).toBe('/ws/bridge');
  });
});

describe('origin matching', () => {
  it('reports the page origin', () => {
    expect(pageOrigin()).toBe(window.location.origin);
  });

  it('accepts an origin on the adapter allow-list and refuses the rest', () => {
    expect(() => assertBridgePolicy(DEFAULT_BRIDGE_URL, [window.location.origin])).toBeTruthy();
    expect(() => assertBridgePolicy(DEFAULT_BRIDGE_URL, ['http://mock.local'])).toThrow(
      /not on the adapter allow-list/,
    );
  });

  it('rejects a frame whose origin disagrees with the page', () => {
    expect(() => assertFrameOrigin(window.location.origin)).not.toThrow();
    expect(() => assertFrameOrigin(window.location.origin.replace(/\/$/, '') + '/')).not.toThrow();
    expect(() => assertFrameOrigin('https://evil.example')).toThrow(OriginPolicyError);
    expect(() => assertFrameOrigin(undefined)).toThrow(/missing its origin field/);
  });
});

describe('inbound frame validation', () => {
  it('accepts a HEARTBEAT_ACK and keeps only bounded fields', () => {
    const frame = validateInboundFrame({
      protocol_version: '1.0',
      type: 'HEARTBEAT_ACK',
      session_token: 'bst_abc',
    });
    expect(frame).toMatchObject({ type: 'HEARTBEAT_ACK', session_token: 'bst_abc' });
  });

  it('validates a SEND_MESSAGE frame', () => {
    const frame = validateInboundFrame({
      protocol_version: PROTOCOL_VERSION,
      type: 'SEND_MESSAGE',
      request_id: 'req_1',
      prompt: 'hello',
      idempotency_key: 'idem_1',
    });
    expect(frame).toMatchObject({ type: 'SEND_MESSAGE', request_id: 'req_1', prompt: 'hello' });
  });

  it('rejects a SEND_MESSAGE without an idempotency key', () => {
    expect(() =>
      validateInboundFrame({ type: 'SEND_MESSAGE', request_id: 'req_1', prompt: 'hello' }),
    ).toThrow(/idempotency_key/);
  });

  it('rejects a prompt beyond the SPEC §6 limit', () => {
    expect(() =>
      validateInboundFrame({
        type: 'SEND_MESSAGE',
        request_id: 'req_1',
        prompt: 'x'.repeat(MAX_PROMPT_CHARS + 1),
        idempotency_key: 'k',
      }),
    ).toThrow(/exceeds/);
  });

  it('rejects an unsupported protocol version', () => {
    expect(() => validateInboundFrame({ protocol_version: '9.9', type: 'HEARTBEAT_ACK' })).toThrow(
      /unsupported protocol_version/,
    );
  });

  it('ignores an unknown frame type instead of dispatching it', () => {
    expect(validateInboundFrame({ type: 'SOMETHING_NEW', payload: {} })).toBeNull();
  });

  it('rejects malformed JSON and non-object frames', () => {
    expect(() => validateInboundFrame('{not json')).toThrow(FrameValidationError);
    expect(() => validateInboundFrame([1, 2, 3])).toThrow(/must be a JSON object/);
  });

  it('stamps every outbound frame with the protocol version', () => {
    expect(outboundFrame('HEARTBEAT', { state: 'READY' })).toEqual({
      protocol_version: '1.0',
      type: 'HEARTBEAT',
      state: 'READY',
    });
  });

  it('bounds oversized text', () => {
    expect(bounded('abcdef', 3)).toBe('abc');
    expect(bounded('abc', 10)).toBe('abc');
  });
});

describe('log redaction', () => {
  it('removes credential-shaped strings', () => {
    const text = 'device devcred_ABCDEFGH1234 token bst_zzzzzzzzzzzz header Bearer abcdefghijklmnop';
    const redacted = redactText(text);
    expect(redacted).not.toContain('devcred_');
    expect(redacted).not.toContain('bst_');
    expect(redacted).not.toContain('Bearer abc');
    expect(redacted).toContain(REDACTED);
  });

  it('describes text by length and hash, never by content', () => {
    const described = describeText('the prompt that must never be logged');
    expect(described.length).toBe('the prompt that must never be logged'.length);
    expect(described.hash).toMatch(/^[0-9a-f]+$/);
    expect(described.preview).toBe(REDACTED);
    expect(JSON.stringify(described)).not.toContain('the prompt that must never be logged');
  });
});
