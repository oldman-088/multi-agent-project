import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatPage } from './Chat';
import { type Message } from '../api/client';

vi.mock('../api/client', () => {
  class ApiError extends Error {
    readonly status: number;
    constructor(status: number, message: string) {
      super(message);
      this.name = 'ApiError';
      this.status = status;
    }
  }
  return {
    ApiError,
    apiClient: {
      listMessages: vi.fn(),
      sendMessage: vi.fn(),
    },
  };
});

import { apiClient } from '../api/client';

const listMessages = vi.mocked(apiClient.listMessages);
const sendMessage = vi.mocked(apiClient.sendMessage);

function message(overrides: Partial<Message>): Message {
  return {
    id: 'm1',
    conversation_id: 'c1',
    role: 'assistant',
    content: 'hi',
    created_at: '2026-01-01T00:00:00.000Z',
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('ChatPage', () => {
  it('loads messages through apiClient.listMessages', async () => {
    listMessages.mockResolvedValue([message({ content: 'hello' })]);

    render(<ChatPage conversationId="c1" />);

    expect(screen.getByTestId('chat-heading')).toBeInTheDocument();
    expect(screen.getByTestId('chat-loading')).toBeInTheDocument();

    const assistant = await screen.findByTestId('assistant-message');
    expect(assistant).toHaveTextContent('hello');
    expect(listMessages).toHaveBeenCalledWith('c1');
  });

  it('sends a message through apiClient.sendMessage and renders the stored reply', async () => {
    listMessages.mockResolvedValue([]);
    sendMessage.mockResolvedValue(
      message({ id: 'm2', role: 'user', content: 'ping', created_at: 't' }),
    );

    render(<ChatPage conversationId="c1" />);
    await screen.findByTestId('message-list');

    await userEvent.type(screen.getByTestId('message-input'), 'ping');
    await userEvent.click(screen.getByTestId('send-button'));

    await waitFor(() => {
      expect(sendMessage).toHaveBeenCalledWith('c1', { content: 'ping' });
    });
    expect(await screen.findByTestId('user-message')).toHaveTextContent('ping');
  });

  it('shows a retryable error when loading fails', async () => {
    listMessages.mockRejectedValueOnce(new Error('Server error'));
    listMessages.mockResolvedValueOnce([message({ content: 'recovered' })]);

    render(<ChatPage conversationId="c1" />);

    expect(await screen.findByTestId('chat-error')).toBeInTheDocument();
    await userEvent.click(screen.getByTestId('chat-retry'));

    expect(await screen.findByTestId('assistant-message')).toHaveTextContent(
      'recovered',
    );
  });
});
