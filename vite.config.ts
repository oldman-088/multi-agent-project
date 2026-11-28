/// <reference types="vitest" />
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

/**
 * Vite + Vitest configuration for the frontend slice.
 *
 * The dev server binds to 0.0.0.0 (so the preview proxy can reach it) and
 * proxies `/api` to the backend. The frontend source only ever uses relative
 * `/api/...` URLs (AGENTS.md §6).
 */
export default defineConfig({
  root: 'frontend',
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 3000,
    // The dev server is reached through the sandbox preview proxy
    // (`https://<port>-<sandbox>.e2b.app`), whose hostname is not predictable,
    // so the host check is relaxed for the local dev server.
    allowedHosts: true,
    proxy: {
      '/api': {
        target: process.env.API_BASE_URL ?? 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    css: false,
  },
});
