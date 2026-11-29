import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

/**
 * Contract test for the containerized frontend (`infrastructure/docker/frontend.Dockerfile`).
 *
 * Task AATM-cd55e4a7 ships a compose stack whose `frontend` service runs
 * `vite preview` on the built `frontend/dist` bundle. `vite preview` does NOT
 * inherit the `server` block, so without an explicit `preview` block the
 * relative `/api/...` and `/ws/...` requests the app makes (AGENTS.md §6
 * forbids hard-coding an origin) would 404 outside the dev server, and the
 * container health check would pass while the app is broken.
 *
 * This test pins the config the image depends on: same port as the dev server,
 * `0.0.0.0` bind, `allowedHosts`, the same proxy table, and a `package.json`
 * script for the container command.
 */

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(here, '..', '..', '..');
const viteConfig = readFileSync(join(repoRoot, 'vite.config.ts'), 'utf8');
const packageJson = JSON.parse(readFileSync(join(repoRoot, 'package.json'), 'utf8')) as {
  scripts: Record<string, string>;
};

/** Extract a `key: { ... }` block by brace matching, so nested blocks stay intact. */
function blockOf(source: string, key: string): string {
  const start = source.indexOf(`${key}: {`);
  if (start === -1) return '';
  let depth = 0;
  for (let index = start + key.length + 1; index < source.length; index += 1) {
    const char = source[index];
    if (char === '{') depth += 1;
    if (char === '}') {
      depth -= 1;
      if (depth === 0) return source.slice(start, index + 1);
    }
  }
  return '';
}

describe('vite preview server used by the frontend image', () => {
  const preview = blockOf(viteConfig, 'preview');
  const server = blockOf(viteConfig, 'server');

  it('declares a preview block (vite preview does not inherit server)', () => {
    expect(preview).not.toBe('');
    expect(preview).toMatch(/host:\s*'0\.0\.0\.0'/);
    expect(preview).toMatch(/port:\s*3000/);
    expect(preview).toMatch(/allowedHosts:\s*true/);
  });

  it('binds preview to the same port as the dev server', () => {
    expect(server).toMatch(/port:\s*3000/);
    expect(preview.match(/port:\s*(\d+)/)?.[1]).toBe(server.match(/port:\s*(\d+)/)?.[1]);
  });

  it('proxies /api and /ws through one shared table for both servers', () => {
    // A single `proxy` const is what guarantees the two servers cannot drift.
    expect(server).toMatch(/\bproxy,\s*\}?/);
    expect(preview).toMatch(/\bproxy,\s*\}?/);
    const shared = blockOf(viteConfig, 'const proxy');
    const table = shared === '' ? viteConfig.slice(0, viteConfig.indexOf('export default')) : shared;
    expect(table).toMatch(/'\/api':\s*{[^}]*target:\s*process\.env\.API_BASE_URL/);
    expect(table).toMatch(/'\/ws':\s*{[^}]*target:\s*process\.env\.API_BASE_URL/);
    expect(table).toMatch(/'\/ws':\s*{[^}]*ws:\s*true/);
    // The loopback fallback keeps `npm run dev` and CI working with no env file.
    expect(table).toContain("'http://127.0.0.1:8000'");
  });

  it('exposes the preview script the container command runs', () => {
    expect(packageJson.scripts.preview).toBe('vite preview');
    expect(packageJson.scripts.build).toBe('vite build');
  });

  it('keeps the app on relative API URLs, so the proxy is the only origin', () => {
    const client = readFileSync(join(repoRoot, 'frontend', 'src', 'api', 'client.ts'), 'utf8');
    expect(client).toMatch(/['"`]\/api\//);
    expect(client).not.toMatch(/https?:\/\/(127\.0\.0\.1|localhost):8000/);
  });
});
