// Message handler: the one dispatcher between validated frames and behaviour
// (SPEC §6 Phase 1.3 "message handler").
//
// The handler is intentionally dumb. It knows the frame vocabulary, calls the request
// manager / adapter cache, and serialises everything it sends back through the bridge
// client. It holds no DOM references and no timers, which is what makes the whole
// protocol layer testable in jsdom without a browser.

import type { ProviderAdapter } from './adapter';
import { loadAdapterFromBridgePayload, AdapterValidationError } from './adapter';
import type { AgentCommandExecutor, AgentCommandOutcome } from './agent-commands';
import type { BridgeClient } from './bridge-client';
import { NexusError, asNexusError } from './errors';
import type { Logger } from './logger';
import type { NormalizedResponse } from './normalizer';
import type { PageStateReporter, PageStateReport } from './page-state';
import type { RequestManager, RequestRecord } from './request-manager';
import { bounded, outboundFrame, type InboundFrame } from '../security/schema';

/** Frames the userscript sends back to the bridge. */
export const OUTBOUND = {
  EVENT: 'EVENT',
  RESPONSE: 'RESPONSE',
  RESPONSE_DELTA: 'RESPONSE_DELTA',
  PAGE_STATE: 'PAGE_STATE',
  ADAPTER_BROKEN: 'ADAPTER_BROKEN',
  VERIFICATION_REQUIRED: 'VERIFICATION_REQUIRED',
  AGENT_COMMAND_RESULT: 'AGENT_COMMAND_RESULT',
  HEARTBEAT: 'HEARTBEAT',
} as const;

export interface MessageHandlerDeps {
  client: Pick<BridgeClient, 'send'>;
  requests: RequestManager;
  pageState: PageStateReporter;
  logger?: Logger;
  getAdapter: () => ProviderAdapter;
  setAdapter: (adapter: ProviderAdapter) => void;
  /** Executes the agent-mode commands the bridge asks for (SPEC §6 Phase 1.3). */
  commands?: AgentCommandExecutor;
  /** The live page state, sent before an errors frame so the bridge can badge it. */
  onVerificationRequired?: (reason: string) => void;
}

export class MessageHandler {
  private readonly deps: MessageHandlerDeps;

  constructor(deps: MessageHandlerDeps) {
    this.deps = deps;
  }

  /** Dispatch one already-validated inbound frame. Returns true when acted upon. */
  handle(frame: InboundFrame): boolean {
    switch (frame.type) {
      case 'HEARTBEAT_ACK':
        this.deps.logger?.debug('bridge.heartbeat_ack', { has_session_token: Boolean(frame.session_token) });
        return true;
      case 'PAIRING_RESULT':
        this.deps.logger?.info('bridge.pairing_result', { ok: frame.ok, reason: frame.reason ?? null });
        return true;
      case 'SEND_MESSAGE':
        this.handleSendMessage(frame);
        return true;
      case 'CANCEL':
        this.handleCancel(frame.request_id);
        return true;
      case 'ADAPTER':
        this.handleAdapter(frame);
        return true;
      case 'AGENT_COMMAND':
        this.handleAgentCommand(frame);
        return true;
      case 'ERROR':
        this.deps.logger?.warn('bridge.error_frame', { code: frame.code, request_id: frame.request_id ?? null });
        return true;
      default:
        return false;
    }
  }

  /**
   * Run an agent-mode command and answer it with exactly one result frame.
   *
   * The bridge is told about the outcome even when the command failed, so a
   * command that never ran is visibly different from one that failed. A failure
   * caused by a verification or login wall is also reported as
   * `VERIFICATION_REQUIRED`, because that is the hard safety boundary: the page
   * was not touched and the owner keeps control.
   */
  private handleAgentCommand(frame: {
    command_id: string;
    command: string;
    arguments?: Record<string, string>;
  }): void {
    const executor = this.deps.commands;
    if (!executor) {
      this.sendAgentCommandResult(frame.command_id, frame.command, {
        ok: false,
        command: frame.command,
        state: this.deps.pageState.report().state,
        data: {},
        error: { code: 'UNSUPPORTED_COMMAND', message: 'agent commands are not available' },
      });
      return;
    }

    const outcome = executor.execute(frame.command, frame.arguments ?? {}, frame.command_id);
    if (outcome.error?.code === 'USER_ACTION_REQUIRED') {
      this.reportVerificationRequired(outcome.error.message);
    }
    this.deps.logger?.info('bridge.agent_command', {
      command_id: frame.command_id,
      command: frame.command,
      ok: outcome.ok,
      state: outcome.state,
      error_code: outcome.error?.code ?? null,
    });
    this.sendAgentCommandResult(frame.command_id, frame.command, outcome);
  }

  /** The single answer to an `AGENT_COMMAND` frame. */
  private sendAgentCommandResult(
    commandId: string,
    command: string,
    outcome: AgentCommandOutcome,
  ): void {
    this.deps.client.send(
      outboundFrame(OUTBOUND.AGENT_COMMAND_RESULT, {
        command_id: bounded(commandId, 128),
        command: bounded(command, 64),
        ok: outcome.ok,
        state: outcome.state,
        data: outcome.data,
        error: outcome.error,
      }),
    );
  }

  private handleSendMessage(frame: {
    request_id: string;
    prompt: string;
    idempotency_key: string;
  }): void {
    try {
      const duplicate = this.deps.requests.isDuplicate(frame.idempotency_key);
      this.deps.requests.handleSendMessage({
        requestId: frame.request_id,
        idempotencyKey: frame.idempotency_key,
        prompt: frame.prompt,
      });
      this.deps.logger?.info('bridge.send_message', {
        request_id: frame.request_id,
        prompt_length: frame.prompt.length,
        duplicate,
      });
    } catch (error) {
      const typed = asNexusError(error, 'SEND_FAILED', frame.request_id);
      this.reportError(typed);
    }
  }

  private handleCancel(requestId: string): void {
    // `cancel()` emits through the request manager's response sink, so the wire sees
    // exactly one cancellation for this request.
    this.deps.requests.cancel(requestId, 'cancelled');
  }

  private handleAdapter(frame: { provider: string; version?: number; yaml: string }): void {
    try {
      const adapter = loadAdapterFromBridgePayload({
        provider: frame.provider,
        version: frame.version,
        yaml: frame.yaml,
      });
      this.deps.setAdapter(adapter);
      this.deps.logger?.info('adapter.updated', {
        provider: adapter.provider,
        version: adapter.version,
      });
    } catch (error) {
      const detail = error instanceof AdapterValidationError ? error.message : String(error);
      this.deps.logger?.error('adapter.rejected', { detail });
      this.sendAdapterBroken(null, 'adapter document failed validation');
    }
  }

  /**
   * Report that the page no longer matches its adapter. `SEND_MESSAGE` handling calls
   * this for `SELECTOR_NOT_FOUND` so the bridge can queue an adapter repair even when
   * the request itself already failed with a typed response.
   */
  reportAdapterBrokenForRequest(error: NexusError): void {
    this.sendAdapterBroken(error.requestId, error.detail);
  }

  /** Stream one delta to the bridge while the provider is still generating. */
  sendDelta(delta: string, fullText: string, record: RequestRecord): void {
    this.deps.client.send(
      outboundFrame(OUTBOUND.RESPONSE_DELTA, {
        request_id: record.requestId,
        delta: bounded(delta, 8_000),
        characters: fullText.length,
      }),
    );
  }

  /** Send the final normalized response. */
  sendResponse(response: NormalizedResponse): void {
    this.deps.client.send(outboundFrame(OUTBOUND.RESPONSE, { response }));
  }

  /** Report a typed error for a request that never produced a response. */
  reportError(error: NexusError): void {
    if (error.code === 'SELECTOR_NOT_FOUND') {
      this.sendAdapterBroken(error.requestId, error.detail);
      return;
    }
    if (error.code === 'USER_ACTION_REQUIRED') {
      this.reportVerificationRequired(error.detail);
      return;
    }
    this.deps.client.send(
      outboundFrame(OUTBOUND.EVENT, {
        request_id: error.requestId,
        code: error.code,
        detail: bounded(error.detail, 300),
      }),
    );
  }

  /** `ADAPTER_BROKEN` carries only the request id and a bounded, selector-free reason. */
  sendAdapterBroken(requestId: string | null, reason: string): void {
    this.deps.client.send(
      outboundFrame(OUTBOUND.ADAPTER_BROKEN, {
        request_id: requestId,
        reason: bounded(reason, 160),
      }),
    );
  }

  /** The hard safety boundary: tell the bridge a human must act, and act no further. */
  reportVerificationRequired(reason: string): void {
    this.deps.client.send(
      outboundFrame(OUTBOUND.VERIFICATION_REQUIRED, {
        request_id: null,
        reason: bounded(reason || 'human action required', 160),
      }),
    );
    this.deps.onVerificationRequired?.(reason);
  }

  /** Publish the page state (used after every phase change). */
  publishPageState(): PageStateReport {
    const report = this.deps.pageState.report();
    this.deps.client.send(
      outboundFrame(OUTBOUND.PAGE_STATE, {
        state: report.state,
        generating: report.generating,
        stop_selectors_present: report.stopSelectorsPresent.length,
        title: bounded(report.title, 200),
        url: bounded(report.url, 2_000),
      }),
    );
    return report;
  }

  /** Heartbeat frame; the client stamps the protocol version. */
  sendHeartbeat(state: string): void {
    this.deps.client.send(outboundFrame(OUTBOUND.HEARTBEAT, { state }));
  }

  /** Re-validate that the adapter the page is using is still the adapter it holds. */
  currentAdapter(): ProviderAdapter {
    return this.deps.getAdapter();
  }
}
