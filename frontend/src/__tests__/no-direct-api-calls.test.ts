import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

/**
 * Enforces the acceptance criterion "no direct calls outside
 * frontend/src/api/client.ts".
 *
 * Every source file under frontend/src (except the client itself and test
 * files) must not reference any transport primitive directly. All network
 * access is centralized in `frontend/src/api/client.ts`, which is the only
 * module allowed to call `fetch`.
 */

const here = dirname(fileURLToPath(import.meta.url));
const srcRoot = join(here, '..');

const FORBIDDEN_PATTERNS: Array<{ name: string; pattern: RegExp }> = [
  { name: 'fetch', pattern: /\bfetch\s*\(/ },
  { name: 'XMLHttpRequest', pattern: /\bXMLHttpRequest\b/ },
  { name: 'axios', pattern: /\baxios\b/ },
  { name: 'sendBeacon', pattern: /\.sendBeacon\s*\(/ },
  { name: 'WebSocket', pattern: /\bnew\s+WebSocket\s*\(/ },
];

function collectSourceFiles(dir: string): string[] {
  const files: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      files.push(...collectSourceFiles(full));
      continue;
    }
    if (/\.(ts|tsx)$/.test(entry)) {
      files.push(full);
    }
  }
  return files;
}

function isExcluded(full: string): boolean {
  const rel = relative(srcRoot, full);
  // The client is the single allowed place for transport calls.
  if (rel === 'api/client.ts') return true;
  // Tests, setup and type declarations are not runtime component code.
  if (rel.endsWith('.test.ts') || rel.endsWith('.test.tsx')) return true;
  if (rel.startsWith('test/')) return true;
  if (rel === 'vite-env.d.ts') return true;
  return false;
}

describe('no direct network calls outside api/client.ts', () => {
  it('all frontend components go through the apiClient', () => {
    const offenders: string[] = [];
    const scanned: string[] = [];

    for (const file of collectSourceFiles(srcRoot)) {
      if (isExcluded(file)) continue;
      scanned.push(relative(srcRoot, file));
      const source = readFileSync(file, 'utf8');
      for (const { name, pattern } of FORBIDDEN_PATTERNS) {
        if (pattern.test(source)) {
          offenders.push(`${relative(srcRoot, file)}: ${name}`);
        }
      }
    }

    expect(scanned.length).toBeGreaterThan(2);
    expect(offenders, `direct transport calls found outside client.ts:\n${offenders.join('\n')}`).toEqual([]);
  });
});
