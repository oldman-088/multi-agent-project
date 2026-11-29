/// <reference types="vitest" />
import { defineConfig } from 'vitest/config';

/**
 * Vitest configuration for the userscript slice (SPEC §6 Phase 1.3 tests).
 *
 * Kept separate from the root `vite.config.ts` because the root config is rooted at
 * `frontend/` and drives the React app; the userscript is framework-free TypeScript
 * that must also run inside a Tampermonkey sandbox. Both share the same jsdom
 * environment and the same installed `vitest`, so CI needs no extra dependency.
 */
export default defineConfig({
  test: {
    environment: 'jsdom',
    globals: true,
    include: ['integrations/userscript/tests/**/*.test.ts'],
    root: '.',
    restoreMocks: true,
  },
});
