import { useCallback, useEffect, useRef, useState } from 'react';
import {
  apiClient,
  ApiError,
  type Approval,
  type Message,
} from '../api/client';
import { useUiPreferences } from '../i18n/context';

interface ChatPageProps {
  /** Conversation the page renders and posts into. */
  conversationId: string;
}

type Status = 'loading' | 'ready' | 'error';

/**
 * ChatPage — streaming-style chat with inline tool-call approvals and sanitized output.
 * Data access goes exclusively through `apiClient` (docs/API.md).
 */
export function ChatPage({ conversationId }: ChatPageProps) {
  const { t } = useUiPreferences();
  const [messages, setMessages] = useState<Message[]>([]);
  const [pendingApprovals, setPendingApprovals] = useState<Approval[]>([]);
  const [status, setStatus] = useState<Status>('loading');
  const [loadError, setLoadError] = useState<string>('');
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [streamingVisible, setStreamingVisible] = useState(false);
  const [sendError, setSendError] = useState<string>('');
  const requestId = useRef(0);
  const streamTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const refreshApprovalsIfSupported = useCallback(async () => {
    if (typeof apiClient.listApprovals !== 'function') return;
    try {
      const items = await apiClient.listApprovals();
      setPendingApprovals(items.filter((a) => a.status === 'pending'));
    } catch {
      // ignore optional approvals refresh error
    }
  }, []);

  const load = useCallback(async () => {
    const current = requestId.current;
    setStatus('loading');
    setLoadError('');
    try {
      const data = await apiClient.listMessages(conversationId);
      if (current !== requestId.current) return;
      setMessages(data);
      setStatus('ready');
      await refreshApprovalsIfSupported();
    } catch (error) {
      if (current !== requestId.current) return;
      setLoadError(error instanceof ApiError ? error.message : 'Failed to load messages');
      setStatus('error');
    }
  }, [conversationId, refreshApprovalsIfSupported]);

  useEffect(() => {
    requestId.current += 1;
    void load();
    return () => {
      if (streamTimer.current) clearTimeout(streamTimer.current);
    };
  }, [load]);

  const handleSend = useCallback(
    async (event: React.FormEvent) => {
      event.preventDefault();
      const content = draft.trim();
      if (!content || sending) return;

      setSending(true);
      setStreamingVisible(true);
      setSendError('');
      const optimistic: Message = {
        id: `local-${Date.now()}`,
        conversation_id: conversationId,
        role: 'user',
        content,
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, optimistic]);
      setDraft('');

      try {
        const stored = await apiClient.sendMessage(conversationId, { content });
        if ('run_id' in stored && stored.run_id) {
          const fresh = await apiClient.listMessages(conversationId);
          setMessages(fresh);
          await refreshApprovalsIfSupported();
          streamTimer.current = setTimeout(() => {
            setStreamingVisible(false);
          }, 250);
        } else {
          setMessages((prev) => [...prev.filter((m) => m.id !== optimistic.id), stored]);
          setStreamingVisible(false);
        }
      } catch (error) {
        setMessages((prev) => prev.filter((m) => m.id !== optimistic.id));
        setStreamingVisible(false);
        setSendError(
          error instanceof ApiError ? error.message : 'Failed to send message',
        );
      } finally {
        setSending(false);
      }
    },
    [draft, sending, conversationId, refreshApprovalsIfSupported],
  );

  const handleApproveTool = useCallback(
    async (approvalId: string) => {
      if (typeof apiClient.decideApproval !== 'function') return;
      try {
        await apiClient.decideApproval(approvalId, { decision: 'approved' });
        const fresh = await apiClient.listMessages(conversationId);
        setMessages(fresh);
        await refreshApprovalsIfSupported();
      } catch (error) {
        setSendError(
          error instanceof ApiError ? error.message : 'Failed to approve tool call',
        );
      }
    },
    [conversationId, refreshApprovalsIfSupported],
  );

  return (
    <section data-testid="chat-page" className="page">
      <h1 data-testid="chat-heading">{t('chatHeading')}</h1>

      {status === 'loading' && (
        <p data-testid="chat-loading">Loading conversation…</p>
      )}

      {status === 'error' && (
        <div data-testid="chat-error" role="alert">
          <p>{loadError}</p>
          <button type="button" data-testid="chat-retry" onClick={() => void load()}>
            Retry
          </button>
        </div>
      )}

      {status === 'ready' && (
        <>
          <ul data-testid="message-list" className="message-list">
            {messages.map((message) => (
              <li
                key={message.id}
                data-testid={
                  message.role === 'assistant'
                    ? 'assistant-message'
                    : message.role === 'tool'
                      ? 'tool-result'
                      : 'user-message'
                }
                className={`message message--${message.role}`}
              >
                <p className="message__content">{message.content}</p>
              </li>
            ))}
          </ul>

          {pendingApprovals.map((approval) => (
            <div key={approval.id} data-testid="tool-call-card" className="card">
              <span className="ltr-island" dir="ltr">
                {approval.tool_name}
              </span>
              <button
                type="button"
                data-testid="approve-tool-button"
                onClick={() => void handleApproveTool(approval.id)}
              >
                {t('approveToolButton')}
              </button>
            </div>
          ))}

          {messages.length === 0 && (
            <p data-testid="chat-empty">No messages yet. Start the conversation.</p>
          )}

          <form onSubmit={handleSend} data-testid="chat-form" className="row-item">
            <label className="sr-only" htmlFor="chat-message-input">
              Message
            </label>
            <input
              id="chat-message-input"
              data-testid="message-input"
              value={draft}
              disabled={sending}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="Type a message"
            />
            <button type="submit" data-testid="send-button" disabled={sending}>
              {sending ? t('sendingButton') : t('sendButton')}
            </button>
          </form>

          {(sending || streamingVisible) && (
            <p data-testid="streaming-indicator" aria-live="polite">
              {t('generatingIndicator')}
            </p>
          )}

          {sendError && (
            <p data-testid="chat-send-error" role="alert">
              {sendError}
            </p>
          )}
        </>
      )}
    </section>
  );
}

export default ChatPage;
