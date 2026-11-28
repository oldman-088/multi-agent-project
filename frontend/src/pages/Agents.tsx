import { useCallback, useEffect, useState } from 'react';
import {
  apiClient,
  ApiError,
  type Agent,
  type AgentRuntime,
} from '../api/client';

type Status = 'loading' | 'ready' | 'error';

const RUNTIMES: AgentRuntime[] = ['native', 'langgraph', 'software_team'];

/**
 * AgentsPage — list and create agents.
 *
 * All data access goes through `apiClient` (docs/API.md): the list is read
 * with `listAgents`, creation with `createAgent`, removal with `deleteAgent`.
 * The page performs no network requests of its own.
 */
export function AgentsPage() {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [status, setStatus] = useState<Status>('loading');
  const [loadError, setLoadError] = useState<string>('');

  const [name, setName] = useState('');
  const [goal, setGoal] = useState('');
  const [runtime, setRuntime] = useState<AgentRuntime>('native');
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState('');

  const load = useCallback(async () => {
    setStatus('loading');
    setLoadError('');
    try {
      const data = await apiClient.listAgents();
      setAgents(data);
      setStatus('ready');
    } catch (error) {
      setLoadError(
        error instanceof ApiError ? error.message : 'Failed to load agents',
      );
      setStatus('error');
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCreate = useCallback(
    async (event: React.FormEvent) => {
      event.preventDefault();
      if (!name.trim() || !goal.trim() || creating) return;

      setCreating(true);
      setFormError('');
      try {
        const created = await apiClient.createAgent({
          name: name.trim(),
          goal: goal.trim(),
          runtime,
        });
        setAgents((prev) => [...prev, created]);
        setName('');
        setGoal('');
        setRuntime('native');
      } catch (error) {
        setFormError(
          error instanceof ApiError ? error.message : 'Failed to create agent',
        );
      } finally {
        setCreating(false);
      }
    },
    [name, goal, runtime, creating],
  );

  const handleDelete = useCallback(
    async (id: string) => {
      setFormError('');
      try {
        await apiClient.deleteAgent(id);
        setAgents((prev) => prev.filter((agent) => agent.id !== id));
      } catch (error) {
        setFormError(
          error instanceof ApiError ? error.message : 'Failed to delete agent',
        );
      }
    },
    [],
  );

  return (
    <section data-testid="agents-page" className="page">
      <h1 data-testid="agents-heading">Agents</h1>

      <form onSubmit={handleCreate} data-testid="agent-form" className="agent-form">
        <label htmlFor="agent-name-input">Name</label>
        <input
          id="agent-name-input"
          data-testid="agent-name-input"
          value={name}
          disabled={creating}
          onChange={(event) => setName(event.target.value)}
        />

        <label htmlFor="agent-goal-input">Goal</label>
        <input
          id="agent-goal-input"
          data-testid="agent-goal-input"
          value={goal}
          disabled={creating}
          onChange={(event) => setGoal(event.target.value)}
        />

        <label htmlFor="agent-runtime-select">Runtime</label>
        <select
          id="agent-runtime-select"
          data-testid="agent-runtime-select"
          value={runtime}
          disabled={creating}
          onChange={(event) => setRuntime(event.target.value as AgentRuntime)}
        >
          {RUNTIMES.map((value) => (
            <option key={value} value={value}>
              {value}
            </option>
          ))}
        </select>

        <button type="submit" data-testid="save-agent-button" disabled={creating}>
          {creating ? 'Saving…' : 'Save agent'}
        </button>

        {formError && (
          <p data-testid="agents-error" role="alert">
            {formError}
          </p>
        )}
      </form>

      {status === 'loading' && <p data-testid="agents-loading">Loading agents…</p>}

      {status === 'error' && (
        <div data-testid="agents-load-error" role="alert">
          <p>{loadError}</p>
          <button type="button" data-testid="agents-retry" onClick={() => void load()}>
            Retry
          </button>
        </div>
      )}

      {status === 'ready' && (
        <>
          {agents.length === 0 ? (
            <p data-testid="agents-empty">No agents yet. Create your first one.</p>
          ) : (
            <ul data-testid="agents-list" className="agents-list">
              {agents.map((agent) => (
                <li key={agent.id} data-testid="agent-row" data-agent-id={agent.id}>
                  <span data-testid="agent-row-name">{agent.name}</span>
                  <span data-testid="agent-row-goal">{agent.goal}</span>
                  <span data-testid="agent-row-runtime">{agent.runtime}</span>
                  <button
                    type="button"
                    data-testid="delete-agent-button"
                    onClick={() => void handleDelete(agent.id)}
                  >
                    Delete
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}

export default AgentsPage;
