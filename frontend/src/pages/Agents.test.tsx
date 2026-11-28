import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AgentsPage } from './Agents';
import { type Agent } from '../api/client';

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
      listAgents: vi.fn(),
      createAgent: vi.fn(),
      deleteAgent: vi.fn(),
    },
  };
});

import { apiClient, ApiError } from '../api/client';

const listAgents = vi.mocked(apiClient.listAgents);
const createAgent = vi.mocked(apiClient.createAgent);
const deleteAgent = vi.mocked(apiClient.deleteAgent);

function agent(overrides: Partial<Agent>): Agent {
  return {
    id: 'a1',
    name: 'Research Agent',
    goal: 'Research topics.',
    runtime: 'native',
    created_at: '2026-01-01T00:00:00.000Z',
    updated_at: '2026-01-01T00:00:00.000Z',
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('AgentsPage', () => {
  it('lists agents through apiClient.listAgents', async () => {
    listAgents.mockResolvedValue([agent({ name: 'Research Agent' })]);

    render(<AgentsPage />);

    expect(screen.getByTestId('agents-heading')).toBeInTheDocument();
    expect(screen.getByTestId('agents-loading')).toBeInTheDocument();

    expect(await screen.findByTestId('agent-row')).toHaveTextContent(
      'Research Agent',
    );
    expect(listAgents).toHaveBeenCalledTimes(1);
  });

  it('creates an agent through apiClient.createAgent and appends it to the list', async () => {
    listAgents.mockResolvedValue([]);
    const created = agent({ id: 'a2', name: 'Writer Agent' });
    createAgent.mockResolvedValue(created);

    render(<AgentsPage />);
    await screen.findByTestId('agents-empty');

    await userEvent.type(screen.getByTestId('agent-name-input'), 'Writer Agent');
    await userEvent.type(screen.getByTestId('agent-goal-input'), 'Write.');
    await userEvent.selectOptions(screen.getByTestId('agent-runtime-select'), 'native');
    await userEvent.click(screen.getByTestId('save-agent-button'));

    await waitFor(() => {
      expect(createAgent).toHaveBeenCalledWith({
        name: 'Writer Agent',
        goal: 'Write.',
        runtime: 'native',
      });
    });
    expect(await screen.findByTestId('agent-row')).toHaveTextContent(
      'Writer Agent',
    );
  });

  it('deletes an agent through apiClient.deleteAgent', async () => {
    listAgents.mockResolvedValue([agent({ name: 'Gone Agent' })]);
    deleteAgent.mockResolvedValue(undefined);

    render(<AgentsPage />);
    await screen.findByTestId('agent-row');

    await userEvent.click(screen.getByTestId('delete-agent-button'));

    await waitFor(() => {
      expect(deleteAgent).toHaveBeenCalledWith('a1');
    });
    await waitFor(() => {
      expect(screen.queryByTestId('agent-row')).not.toBeInTheDocument();
    });
  });

  it('shows an error when creating an agent fails', async () => {
    listAgents.mockResolvedValue([]);
    createAgent.mockRejectedValue(new ApiError(400, 'Invalid agent'));

    render(<AgentsPage />);
    await screen.findByTestId('agents-empty');

    await userEvent.type(screen.getByTestId('agent-name-input'), 'X');
    await userEvent.type(screen.getByTestId('agent-goal-input'), 'Y');
    await userEvent.click(screen.getByTestId('save-agent-button'));

    expect(await screen.findByTestId('agents-error')).toHaveTextContent(
      'Invalid agent',
    );
  });
});
