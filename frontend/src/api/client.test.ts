import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiClient, ApiError } from './client';

type FetchMock = ReturnType<typeof vi.fn>;

function jsonResponse(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => (body === undefined ? '' : JSON.stringify(body)),
  };
}

let fetchMock: FetchMock;

beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('apiClient — agents', () => {
  it('listAgents GETs /api/agents and returns the parsed array', async () => {
    const agents = [{ id: 'a1', name: 'A', goal: 'G', runtime: 'native' }];
    fetchMock.mockResolvedValue(jsonResponse(agents));

    const result = await apiClient.listAgents();

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/agents');
    expect(init.method).toBe('GET');
    expect(result).toEqual(agents);
  });

  it('createAgent POSTs the input as JSON', async () => {
    const input = { name: 'A', goal: 'G', runtime: 'native' as const };
    const created = { id: 'a2', ...input, created_at: 't', updated_at: 't' };
    fetchMock.mockResolvedValue(jsonResponse(created, 201));

    const result = await apiClient.createAgent(input);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/agents');
    expect(init.method).toBe('POST');
    expect(init.headers).toEqual({ 'Content-Type': 'application/json' });
    expect(JSON.parse(init.body as string)).toEqual(input);
    expect(result).toEqual(created);
  });

  it('getAgent substitutes the {id} placeholder and encodes it', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ id: 'a/b', name: 'A' }));
    await apiClient.getAgent('a/b');
    const [url] = fetchMock.mock.calls[0] as [string];
    expect(url).toBe('/api/agents/a%2Fb');
  });

  it('deleteAgent issues a DELETE and resolves undefined on 204', async () => {
    fetchMock.mockResolvedValue(jsonResponse(undefined, 204));
    await expect(apiClient.deleteAgent('a1')).resolves.toBeUndefined();
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/agents/a1');
    expect(init.method).toBe('DELETE');
  });

  it('listAgentVersions reads /api/agents/{id}/versions', async () => {
    fetchMock.mockResolvedValue(jsonResponse([{ id: 'v1', agent_id: 'a1', version: 1, config: {}, created_at: 't' }]));
    await apiClient.listAgentVersions('a1');
    const [url] = fetchMock.mock.calls[0] as [string];
    expect(url).toBe('/api/agents/a1/versions');
  });
});

describe('apiClient — conversations and chat', () => {
  it('listConversations GETs /api/conversations', async () => {
    fetchMock.mockResolvedValue(jsonResponse([{ id: 'c1', agent_id: 'a1', title: 'T', created_at: 't' }]));
    await apiClient.listConversations();
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/conversations');
  });

  it('listMessages reads /api/conversations/{id}/messages', async () => {
    fetchMock.mockResolvedValue(jsonResponse([{ id: 'm1', conversation_id: 'c1', role: 'user', content: 'hi', created_at: 't' }]));
    await apiClient.listMessages('c1');
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/conversations/c1/messages');
  });

  it('sendMessage POSTs the content to the conversation', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ id: 'm2', conversation_id: 'c1', role: 'user', content: 'hello', created_at: 't' }, 201));
    const result = await apiClient.sendMessage('c1', { content: 'hello' });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/conversations/c1/messages');
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body as string)).toEqual({ content: 'hello' });
    expect(result.content).toBe('hello');
  });
});

describe('apiClient — runs', () => {
  it('listRuns and getRunEvents hit the documented paths', async () => {
    fetchMock.mockResolvedValue(jsonResponse([]));
    await apiClient.listRuns();
    await apiClient.getRunEvents('r1');
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/runs');
    expect(fetchMock.mock.calls[1]?.[0]).toBe('/api/runs/r1/events');
  });
});

describe('apiClient — error handling', () => {
  it('throws ApiError with status and detail on a 4xx response', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ detail: 'Not found' }, 404));
    await expect(apiClient.getAgent('missing')).rejects.toThrowError(ApiError);
    await expect(apiClient.getAgent('missing')).rejects.toMatchObject({
      status: 404,
      message: 'Not found',
    });
  });

  it('throws ApiError(0) when the transport fails', async () => {
    fetchMock.mockRejectedValue(new TypeError('boom'));
    await expect(apiClient.listAgents()).rejects.toMatchObject({ status: 0 });
  });
});
