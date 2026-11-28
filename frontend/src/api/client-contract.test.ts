import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { API_ENDPOINTS } from './client';

/**
 * Guard that `docs/API.md` and `frontend/src/api/client.ts` cannot drift apart.
 *
 * The task explicitly requires wiring the pages to the contract and "fixing the
 * differences before merging". This test parses the machine-readable endpoint
 * table in docs/API.md and asserts it is exactly the set of endpoints the
 * client implements — in both directions. A new endpoint on either side fails
 * the build until the other side is updated.
 */

const here = dirname(fileURLToPath(import.meta.url));
const docsPath = join(here, '..', '..', '..', 'docs', 'API.md');

const ENDPOINT_ROW = /^\|\s*(GET|POST|PATCH|DELETE|PUT)\s*\|\s*([^|]+?)\s*\|/gm;

function documentedEndpoints(): string[] {
  const markdown = readFileSync(docsPath, 'utf8');
  const found: string[] = [];
  for (const match of markdown.matchAll(ENDPOINT_ROW)) {
    const method = match[1].toUpperCase();
    const path = match[2].trim();
    found.push(`${method} ${path}`);
  }
  return found.sort();
}

function implementedEndpoints(): string[] {
  return Object.entries(API_ENDPOINTS)
    .map(([name, endpoint]) => ({ name, endpoint }))
    .map(({ endpoint }) => `${endpoint.method.toUpperCase()} ${endpoint.path}`)
    .sort();
}

describe('docs/API.md ↔ apiClient contract consistency', () => {
  it('the documented endpoint table matches the client implementation exactly', () => {
    const documented = documentedEndpoints();
    const implemented = implementedEndpoints();

    expect(documented.length).toBeGreaterThan(0);
    expect(implemented).toEqual(documented);
  });

  it('documents one entry per client method with no duplicates', () => {
    const documented = documentedEndpoints();

    // No duplicate (method, path) rows in the contract.
    expect(new Set(documented).size).toBe(documented.length);
    // One client method per documented row and vice versa.
    expect(documented.length).toBe(Object.keys(API_ENDPOINTS).length);
  });
});
