// The generated bundle must actually run, not merely parse.
//
// `dist/nexus.user.js` is a build artifact, so the source tests above can all pass while
// the bundle is broken (a bad shebang, a leaked TypeScript keyword, a module that never
// registers). This test builds the bundle with the real build script, checks its shape,
// and evaluates it in a jsdom window with a fake socket — the same entry point a
// Tampermonkey install would hit.

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';

// eslint-disable-next-line @typescript-eslint/no-var-requires
const here = dirname(fileURLToPath(import.meta.url));

interface BuiltBundle {
  bundle: string;
  modules: number;
  adapters: Record<string, string>;
}

let built: BuiltBundle;
let buildModule: typeof import('../src/build.mjs');

beforeAll(async () => {
  buildModule = await import('../src/build.mjs');
  built = buildModule.build({ write: false });
});

afterAll(() => {
  void buildModule;
});

describe('generated bundle', () => {
  it('bundles every source module with both adapters embedded', () => {
    expect(buildModule.build).toBeTypeOf('function');
    expect(built.modules).toBeGreaterThanOrEqual(16);
    expect(Object.keys(built.adapters).sort()).toEqual(['generic', 'mock']);
    expect(built.adapters.mock).toContain('provider: mock');
    expect(built.adapters.mock).toContain('#prompt-textarea');
  });

  it('carries the Tampermonkey metadata and no TypeScript syntax', () => {
    expect(built.bundle.startsWith('/* NEXUS Agent OS userscript bundle')).toBe(true);
    expect(built.bundle).toContain('// ==UserScript==');
    expect(built.bundle).toContain('// @connect      127.0.0.1');
    // A leaked type assertion or interface would make the script unusable in a browser.
    for (const leaked of [' as const', ': string;', 'interface ', 'export function']) {
      expect(built.bundle).not.toContain(leaked);
    }
  });

  it('contains the generated file on disk and matches what it builds (not stale)', () => {
    const onDisk = readFileSync(join(here, '..', 'dist', 'nexus.user.js'), 'utf8');
    expect(onDisk).toBe(built.bundle);
  });

  it('evaluates in a jsdom window and exposes the runtime API', () => {
    const runner = new Function('window', 'document', 'globalThis', built.bundle);
    const sandboxGlobal = globalThis as Record<string, unknown> & typeof globalThis;
    const previous = sandboxGlobal.__NEXUS_USERSCRIPT_NO_AUTOSTART__;
    sandboxGlobal.__NEXUS_USERSCRIPT_NO_AUTOSTART__ = true;
    try {
      runner(window, document, globalThis);
    } finally {
      sandboxGlobal.__NEXUS_USERSCRIPT_NO_AUTOSTART__ = previous;
    }
    const api = (window as unknown as { NexusUserscript?: Record<string, unknown> }).NexusUserscript;
    expect(api).toBeDefined();
    expect(api?.version).toBe('1.0.0');
    expect(typeof api?.createRuntime).toBe('function');
    expect(typeof api?.boot).toBe('function');
  });

  it('boots nothing when the browser has not been paired', () => {
    const api = (
      window as unknown as {
        NexusUserscript: { createRuntime: (options: Record<string, unknown>) => { status: () => string } };
      }
    ).NexusUserscript;
    const runtime = api.createRuntime({
      storage: { get: (_key: string, fallback: string) => fallback, set: vi.fn() },
      socketFactory: vi.fn(),
      logger: { info: vi.fn(), warn: vi.fn(), error: vi.fn(), debug: vi.fn() },
    });
    expect(runtime.status()).toBe('unconfigured');
  });
});
