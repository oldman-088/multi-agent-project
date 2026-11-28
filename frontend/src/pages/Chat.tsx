import { useCallback, useEffect, useRef, useState } from 'react';
import { apiClient, ApiError, type Message } from '../api/client';

interface ChatPageProps {
  /** Conversation the page renders and posts into. */
  conversationId: string;
}

type Status = 'loading' | 'ready' | 'error';

/**
 * ChatPage — streaming-style chat for a single conversation.
 *
 * Data access is exclusively through `apiClient` (docs/API.md): messages are
 * read with `listMessages` and user messages are sent with `sendMessage`. The
 * page never performs network requests itself.
 */
export function ChatPage({ conversationId }: ChatPageProps) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [status, setStatus] = useState<Status>('loading');
  const [loadError, setLoadError] = useState<string>('');
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string>('');
  const requestId = useRef(0);

  const load = useCallback(async () => {
    const current = requestId.current;
    setStatus('loading');
    setLoadError('');
    try {
      const data = await apiClient.listMessages(conversationId);
      // Guard against a newer load superseding this one.
      if (current !== requestId.current) return;
      setMessages(data);
      setStatus('ready');
    } catch (error) {
      if (current !== requestId.current) return;
      setLoadError(error instanceof ApiError ? error.message : 'Failed to load messages');
      setStatus('error');
    }
  }, [conversationId]);

  useEffect(() => {
    requestId.current += 1;
    void load();
  }, [load]);

  const handleSend = useCallback(
    async (event: React.FormEvent) => {
      event.preventDefault();
      const content = draft.trim();
      if (!content || sending) return;

      setSending(true);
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
        setMessages((prev) => [...prev.filter((m) => m.id !== optimistic.id), stored]);
      } catch (error) {
        setMessages((prev) => prev.filter((m) => m.id !== optimistic.id));
        setSendError(
          error instanceof ApiError ? error.message : 'Failed to send message',
        );
      } finally {
        setSending(false);
      }
    },
    [draft, sending, conversationId],
  );

  return (
    <section data-testid="chat-page" className="page">
      <h1 data-testid="chat-heading">Chat</h1>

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
                  message.role === 'assistant' ? 'assistant-message' : 'user-message'
                }
                className={`message message--${message.role}`}
              >
                <p className="message__content">{message.content}</p>
              </li>
            ))}
          </ul>

          {messages.length === 0 && (
            <p data-testid="chat-empty">No messages yet. Start the conversation.</p>
          )}

          <form onSubmit={handleSend} data-testid="chat-form">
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
              {sending ? 'Sending…' : 'Send'}
            </button>
          </form>

          {sending && (
            <p data-testid="streaming-indicator" aria-live="polite">
              Generating…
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
