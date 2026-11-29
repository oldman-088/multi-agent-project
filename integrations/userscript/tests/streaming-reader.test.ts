// Streaming reader + completion detection (SPEC §6 Phase 1.3).
//
// The three rules under test are the ones the spec fixes explicitly:
//   - deltas are emitted *while* the provider is generating;
//   - completion requires the indicator to disappear AND the text to be stable;
//   - a provider that never finishes raises GENERATION_TIMEOUT instead of hanging.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  StreamingReader,
  commonPrefixLength,
  diffStreamText,
} from '../src/core/streaming-reader';
import type { NexusError } from '../src/core/errors';
import { mockAdapter, renderMockPage, show, hide } from './fixtures';

let clock = 1_000_000;
const clockNow = () => clock;

export function setClock(value: number): void {
  clock = value;
}

export function advanceClock(ms: number): void {
  clock += ms;
}

function readerFor(
  onDelta = vi.fn(),
  onComplete = vi.fn(),
  onError = vi.fn(),
  adapterOverrides: { stable_ms?: number; timeout_ms?: number } = {},
) {
  const adapter = mockAdapter();
  if (adapterOverrides.stable_ms || adapterOverrides.timeout_ms) {
    adapter.completion = {
      stable_ms: adapterOverrides.stable_ms ?? adapter.completion.stable_ms,
      timeout_ms: adapterOverrides.timeout_ms ?? adapter.completion.timeout_ms,
    };
  }
  const reader = new StreamingReader({
    adapter,
    onDelta,
    onComplete,
    onError,
    pollMs: 5,
    now: clockNow,
  });
  return { reader, onDelta, onComplete, onError };
}

beforeEach(() => {
  renderMockPage();
  setClock(1_000_000);
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe('stream text diffing', () => {
  it('returns the appended suffix for an append-only stream', () => {
    expect(diffStreamText('Hello', 'Hello world')).toEqual({ delta: ' world', kind: 'append' });
    expect(diffStreamText('', 'first')).toEqual({ delta: 'first', kind: 'append' });
    expect(diffStreamText('same', 'same')).toEqual({ delta: '', kind: 'none' });
  });

  it('returns the changed middle span when a provider rewrites earlier text', () => {
    const result = diffStreamText('The cat sat', 'The dog sat');
    expect(result.kind).toBe('rewrite');
    expect(result.delta).toBe('dog');
  });

  it('measures the common prefix', () => {
    expect(commonPrefixLength('abc', 'abd')).toBe(2);
    expect(commonPrefixLength('abc', 'abc')).toBe(3);
    expect(commonPrefixLength('', 'abc')).toBe(0);
  });
});

describe('streaming reader', () => {
  it('emits deltas while the provider is generating', () => {
    const { reader, onDelta } = readerFor();
    const reply = document.getElementById('assistant-reply')!;
    show('generating-spinner');
    reader.start();

    reply.textContent = 'Assistant ';
    reader.pump();
    reply.textContent = 'Assistant response';
    reader.pump();
    reply.textContent = 'Assistant response text';
    reader.pump();

    expect(onDelta.mock.calls.map((call) => call[0])).toEqual([
      'Assistant ',
      'response',
      ' text',
    ]);
    expect(onDelta.mock.calls[0][1]).toBe('Assistant ');
    expect(reader.stats.deltas).toBe(3);
    expect(reader.stats.characters).toBe('Assistant response text'.length);
    reader.stop();
  });

  it('does not complete while the generating indicator is still visible', () => {
    const { reader, onComplete } = readerFor();
    const reply = document.getElementById('assistant-reply')!;
    show('generating-spinner');
    reader.start();
    reply.textContent = 'Partial answer';
    reader.pump();

    advanceClock(200);
    reader.checkCompletion(clockNow() + 10_000);
    expect(onComplete).not.toHaveBeenCalled();
    reader.stop();
  });

  it('completes once the indicator is gone and the text has been stable for stable_ms', () => {
    const onComplete = vi.fn();
    const { reader } = readerFor(vi.fn(), onComplete, vi.fn(), { stable_ms: 50 });
    const reply = document.getElementById('assistant-reply')!;
    show('generating-spinner');
    reader.start();
    reply.textContent = 'Final answer';
    reader.pump();

    hide('generating-spinner');
    const now = clockNow();
    reader.checkCompletion(now + 10); // not stable long enough yet
    expect(onComplete).not.toHaveBeenCalled();
    reader.checkCompletion(now + 80); // stable for > 50ms, indicator gone
    expect(onComplete).toHaveBeenCalledWith('Final answer');
    reader.stop();
  });

  it('never completes on an empty answer', () => {
    const { reader, onComplete } = readerFor(vi.fn(), vi.fn(), vi.fn(), { stable_ms: 10 });
    reader.start();
    reader.checkCompletion(clockNow() + 1_000);
    expect(onComplete).not.toHaveBeenCalled();
    reader.stop();
  });

  it('raises GENERATION_TIMEOUT at the hard ceiling', () => {
    const onError = vi.fn();
    const { reader } = readerFor(vi.fn(), vi.fn(), onError, { timeout_ms: 500 });
    reader.start();
    document.getElementById('assistant-reply')!.textContent = 'still going';
    reader.pump();
    show('generating-spinner');
    reader.checkCompletion(clockNow() + 10_000);
    expect(onError).toHaveBeenCalledTimes(1);
    const error = onError.mock.calls[0][0] as NexusError;
    expect(error.code).toBe('GENERATION_TIMEOUT');
    // A timeout ends the read but is not a completion.
    expect(reader.stats.completedAt).toBeNull();
    expect(reader.stats.endedAt).not.toBeNull();
  });

  it('reads through the adapter selector, so a redesigned page yields no deltas', () => {
    const { reader, onDelta } = readerFor();
    document.getElementById('assistant-reply')!.className = 'reply-v2';
    reader.start();
    reader.pump();
    expect(onDelta).not.toHaveBeenCalled();
    reader.stop();
  });
});
