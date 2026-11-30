// Request manager (SPEC §6 Phase 1.3 / §6 Phase 1 "Duplicate protection").
//
// Every prompt the bridge sends becomes a `RequestRecord` here. The manager:
//   - keys records by idempotency key so a redelivered frame can never submit twice;
//   - submits through the page (input → send), then hands the reply container to the
//     streaming reader;
//   - enforces `UNCERTAIN_SUBMISSION`: if a record was mid-flight when the socket
//     dropped or the page was restored from the back/forward cache, it is reported as
//     uncertain and never resubmitted automatically;
//   - maps page-level failure rules onto the eight typed errors;
//   - normalises the outcome with `normalizeResponse` and hands it to the sink.

import { type ProviderAdapter, assertSelectorsPresent } from './adapter';
import { NexusError, asNexusError, type ErrorCode } from './errors';
import { isPresent, queryActive } from './dom';
import type { Logger } from './logger';
import { normalizeResponse, type NormalizedResponse, type NormalizedStatus } from './normalizer';
import { StreamingReader } from './streaming-reader';

export type RequestPhase =
  | 'received'
  | 'submitting'
  | 'generating'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'uncertain';

export interface RequestRecord {
  requestId: string;
  idempotencyKey: string;
  connectionId: string;
  prompt: string;
  phase: RequestPhase;
  startedAt: number;
  /** True once the prompt text was written into the provider input. */
  submitted: boolean;
  deltas: number;
  characters: number;
  lastDeltaAt: number | null;
  error: NexusError | null;
}

export interface RequestManagerOptions {
  /** Resolved on every use, so an adapter pushed by the bridge takes effect live. */
  getAdapter: () => ProviderAdapter;
  logger?: Logger;
  /**
   * Where normalized responses go (usually `bridge.send(RESPONSE …)`). Every
   * completed, failed, cancelled, or uncertain request produces exactly one.
   */
  onResponse: (response: NormalizedResponse) => void;
  /** Streaming progress, forwarded to the bridge as its own frame. */
  onStream?: (delta: string, fullText: string, record: RequestRecord) => void;
  /** Called on every phase change, for the page-state badge in the UI. */
  onPhase?: (record: RequestRecord) => void;
  root?: ParentNode;
  connectionId?: string;
  now?: () => number;
  /** Injected by tests so no MutationObserver is needed for pure submit tests. */
  readerFactory?: (handlers: {
    onDelta: (delta: string, fullText: string) => void;
    onComplete: (fullText: string) => void;
    onError: (error: NexusError) => void;
  }) => { start(): void; stop(): void; readonly text?: string };
}

export function inputValueOf(element: Element): string {
  if (element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement) {
    return element.value;
  }
  const attr = element.getAttribute('value');
  if (attr !== null) return attr;
  return element.textContent ?? '';
}

export class RequestManager {
  private readonly logger?: Logger;
  private options: RequestManagerOptions;
  private readonly root: ParentNode;
  private readonly records = new Map<string, RequestRecord>();
  private readonly terminalPhases = new Set<RequestPhase>([
    'completed',
    'failed',
    'cancelled',
    'uncertain',
  ]);
  private readonly byIdempotencyKey = new Map<string, RequestRecord>();
  private activeReader: { stop(): void; readonly text?: string } | null = null;
  private lastStreamText = '';
  private activeRecord: RequestRecord | null = null;

  constructor(options: RequestManagerOptions) {
    this.options = options;
    this.logger = options.logger;
    this.root = options.root ?? document;
  }

  /** Install the stream/phase sinks after construction (the response sink is fixed). */
  bind(sinks: Partial<Pick<RequestManagerOptions, 'onStream' | 'onPhase'>>): void {
    this.options = { ...this.options, ...sinks };
  }

  private get adapter(): ProviderAdapter {
    return this.options.getAdapter();
  }

  get recordCount(): number {
    return this.records.size;
  }

  get active(): RequestRecord | null {
    return this.activeRecord;
  }

  find(requestId: string): RequestRecord | undefined {
    return this.records.get(requestId);
  }

  findByIdempotencyKey(key: string): RequestRecord | undefined {
    return this.byIdempotencyKey.get(key);
  }

  /** True when this idempotency key was already delivered (duplicate protection). */
  isDuplicate(idempotencyKey: string): boolean {
    return this.byIdempotencyKey.has(idempotencyKey);
  }

  private setPhase(record: RequestRecord, phase: RequestPhase): void {
    record.phase = phase;
    this.options.onPhase?.(record);
  }

  /** Detect an adapter-declared failure state in the page right now. */
  detectFailureState(): NexusError | null {
    for (const rule of this.adapter.capabilities.failure_states ?? []) {
      if (isPresent(rule.selector, this.root)) {
        return new NexusError(rule.error as ErrorCode, {
          detail: `page reports the ${rule.error} state`,
        });
      }
    }
    for (const selector of this.adapter.stop_selectors) {
      if (isPresent(selector, this.root)) {
        // A stop selector is the hard safety boundary: hand control back, never act.
        return new NexusError('USER_ACTION_REQUIRED', {
          detail: 'page shows a verification, login, or terms wall',
        });
      }
    }
    return null;
  }

  /** Write the prompt into the page. Throws typed errors, never raw exceptions. */
  submitPrompt(prompt: string, record: RequestRecord): void {
    assertSelectorsPresent(this.adapter, ['input'], this.root, record.requestId);
    const input = queryActive<HTMLElement>(this.adapter.selectors.input, this.root);
    if (!input) {
      throw new NexusError('SELECTOR_NOT_FOUND', {
        detail: 'input selector resolved to nothing',
        selector: 'input',
        requestId: record.requestId,
      });
    }

    const failure = this.detectFailureState();
    if (failure) {
      throw new NexusError(failure.code, {
        detail: failure.detail,
        requestId: record.requestId,
      });
    }

    try {
      input.focus();
      if (input instanceof HTMLInputElement || input instanceof HTMLTextAreaElement) {
        // Write through the native setter so the provider's own value tracking and
        // change listeners stay consistent with what it sees.
        const prototype = Object.getPrototypeOf(input) as object;
        const setter = Object.getOwnPropertyDescriptor(prototype, 'value')?.set;
        if (setter) setter.call(input, prompt);
        else input.value = prompt;
        input.dispatchEvent(new Event('input', { bubbles: true }));
      } else {
        input.textContent = prompt;
        const InputEventImpl =
          typeof InputEvent === 'function' ? InputEvent : (Event as unknown as typeof InputEvent);
        input.dispatchEvent(new InputEventImpl('input', { bubbles: true }));
      }
      record.submitted = true;
      this.setPhase(record, 'submitting');
    } catch (cause) {
      throw new NexusError('SEND_FAILED', {
        detail: 'could not write the prompt into the provider input',
        requestId: record.requestId,
        cause,
      });
    }
  }

  /** Click the adapter's send control. */
  clickSend(record: RequestRecord): void {
    assertSelectorsPresent(this.adapter, ['send'], this.root, record.requestId);
    const send = queryActive<HTMLElement>(this.adapter.selectors.send, this.root);
    if (!send) {
      throw new NexusError('SELECTOR_NOT_FOUND', {
        detail: 'send selector resolved to nothing',
        selector: 'send',
        requestId: record.requestId,
      });
    }
    try {
      send.click();
    } catch (cause) {
      throw new NexusError('SEND_FAILED', {
        detail: 'the send control threw when clicked',
        requestId: record.requestId,
        cause,
      });
    }
  }

  /**
   * Handle a `SEND_MESSAGE` frame end to end.
   *
   * Returns the record. A duplicate idempotency key returns the existing record and
   * performs no page action at all — the bridge is responsible for de-duplicating
   * across reconnects, and the page must never double-submit.
   */
  handleSendMessage(frame: {
    requestId: string;
    idempotencyKey: string;
    prompt: string;
    connectionId?: string;
  }): RequestRecord {
    const existing = this.byIdempotencyKey.get(frame.idempotencyKey);
    if (existing) {
      this.logger?.info('request.duplicate_ignored', {
        request_id: frame.requestId,
        idempotency_key: frame.idempotencyKey,
      });
      return existing;
    }

    const record: RequestRecord = {
      requestId: frame.requestId,
      idempotencyKey: frame.idempotencyKey,
      connectionId: frame.connectionId ?? this.options.connectionId ?? 'conn_bridge',
      prompt: frame.prompt,
      phase: 'received',
      startedAt: this.options.now?.() ?? Date.now(),
      submitted: false,
      deltas: 0,
      characters: 0,
      lastDeltaAt: null,
      error: null,
    };
    this.records.set(record.requestId, record);
    this.byIdempotencyKey.set(record.idempotencyKey, record);
    this.activeRecord = record;

    this.logger?.info('request.received', {
      request_id: record.requestId,
      prompt_length: record.prompt.length,
    });

    this.start(record);
    return record;
  }

  private start(record: RequestRecord): void {
    try {
      const failure = this.detectFailureState();
      if (failure) throw failure;
      this.submitPrompt(record.prompt, record);
      this.clickSend(record);
      this.setPhase(record, 'generating');
      this.beginStreaming(record);
    } catch (error) {
      this.finish(record, asNexusError(error, 'SEND_FAILED', record.requestId));
    }
  }

  private beginStreaming(record: RequestRecord): void {
    const handlers = {
      onDelta: (delta: string, fullText: string) => {
        record.deltas += 1;
        record.characters = fullText.length;
        record.lastDeltaAt = this.options.now?.() ?? Date.now();
        this.options.onStream?.(delta, fullText, record);
      },
      onComplete: (fullText: string) => {
        this.lastStreamText = fullText;
        this.finish(record, null, fullText);
      },
      onError: (error: NexusError) => {
        this.finish(record, error);
      },
    };

    const reader: { start(): void; stop(): void; readonly text?: string } =
      this.options.readerFactory?.(handlers) ??
      new StreamingReader({
        adapter: this.adapter,
        root: this.root,
        ...handlers,
      });
    this.activeReader = reader;
    reader.start();
  }

  /**
   * Stop whatever is running. Used by `CANCEL`, by `stop`, and when the socket dies
   * mid-request (which is where `UNCERTAIN_SUBMISSION` comes from).
   */
  cancel(
    requestId: string,
    reason: 'cancelled' | 'uncertain' = 'cancelled',
  ): NormalizedResponse | null {
    const record = this.records.get(requestId);
    if (!record) return null;
    // A terminal record is never reported again (UNCERTAIN_SUBMISSION is sent once).
    if (this.terminalPhases.has(record.phase)) return null;

    this.activeReader?.stop();
    this.activeReader = null;
    const error =
      reason === 'uncertain'
        ? new NexusError('UNCERTAIN_SUBMISSION', {
            detail: 'the connection or page was lost after submission; automatic resubmit is blocked',
            requestId,
          })
        : new NexusError('USER_ACTION_REQUIRED', {
            detail: 'the request was cancelled',
            requestId,
          });
    return this.complete(record, error, reason === 'uncertain' ? 'uncertain' : 'cancelled');
  }

  /**
   * A page reload / bfcache restore invalidated the document. Any in-flight request
   * is now uncertain: it may or may not have reached the provider. The manager never
   * resubmits; it reports `UNCERTAIN_SUBMISSION` and lets the owner decide.
   */
  onPageRestored(): NormalizedResponse | null {
    const record = this.incomplete();
    if (!record) return null;
    this.logger?.warn('request.page_restored_uncertain', { request_id: record.requestId });
    return this.cancel(record.requestId, 'uncertain');
  }

  /**
   * Stop the in-flight generation through the provider's own stop control.
   *
   * The page is stopped first — so the provider stops working — and the request is
   * then closed as `cancelled`. That closure is the only path that produces the
   * terminal response, so a stopped request is still reported exactly once.
   *
   * Returns that response, or null when nothing was in flight.
   */
  stopActive(): NormalizedResponse | null {
    const record = this.incomplete();
    const stop = queryActive<HTMLElement>(this.adapter.selectors.stop, this.root);
    if (stop) {
      try {
        stop.click();
      } catch (cause) {
        this.logger?.warn('request.stop_failed', {
          detail: cause instanceof Error ? cause.message : String(cause),
        });
      }
    }
    if (!record) {
      this.activeReader?.stop();
      this.activeReader = null;
      return null;
    }
    return this.cancel(record.requestId, 'cancelled');
  }

  /** The request currently in flight, or null when nothing is outstanding. */
  incomplete(): RequestRecord | null {
    const record = this.activeRecord;
    if (!record) return null;
    return this.terminalPhases.has(record.phase) ? null : record;
  }

  private finish(record: RequestRecord, error: NexusError | null, content?: string): void {
    this.activeReader?.stop();
    this.activeReader = null;
    this.complete(record, error, error ? 'failed' : 'completed', content);
  }

  /**
   * Produce the final response for a record. This is the ONLY place a request becomes
   * terminal, and therefore the only place `onResponse` fires — so a request can never
   * be reported twice, whatever combination of close, cancel, and restore caused it.
   */
  private complete(
    record: RequestRecord,
    error: NexusError | null,
    status: NormalizedStatus,
    content?: string,
  ): NormalizedResponse {
    const now = this.options.now?.() ?? Date.now();
    record.error = error;
    this.setPhase(
      record,
      status === 'completed'
        ? 'completed'
        : status === 'uncertain'
          ? 'uncertain'
          : status === 'cancelled'
            ? 'cancelled'
            : 'failed',
    );
    const response = normalizeResponse({
      requestId: record.requestId,
      idempotencyKey: record.idempotencyKey,
      connectionId: record.connectionId,
      provider: this.adapter.provider,
      status,
      content: content ?? this.activeReader?.text ?? this.lastStreamText ?? '',
      error: error ? { code: error.code, message: error.detail || error.code } : null,
      durationMs: now - record.startedAt,
    });
    this.logger?.info('request.finished', {
      request_id: record.requestId,
      status,
      error_code: error?.code ?? null,
      response_length: response.content.length,
      duration_ms: response.duration_ms,
      deltas: record.deltas,
    });
    this.options.onResponse(response);
    if (this.activeRecord === record) this.activeRecord = null;
    return response;
  }
}
