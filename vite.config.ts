/// <reference types="vitest" />
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

/**
 * Shared proxy table for both servers.
 *
 * The frontend source only ever uses relative `/api/...` and `/ws/...` URLs
 * (AGENTS.md §6), so whichever server answers the browser has to forward those
 * two prefixes to the backend. `API_BASE_URL` is the single knob: loopback in
 * the direct dev flow, `http://backend:8000` inside docker-compose.
 */
const proxy = {
  '/api': {
    target: process.env.API_BASE_URL ?? 'http://127.0.0.1:8000',
    changeOrigin: true,
  },
  '/ws': {
    target: process.env.API_BASE_URL ?? 'http://127.0.0.1:8000',
    changeOrigin: true,
    ws: true,
  },
};

/**
 * Vite + Vitest configuration for the frontend slice.
 *
 * The dev server binds to 0.0.0.0 (so the preview proxy can reach it) and
 * proxies `/api` and `/ws` to the backend. `preview` mirrors the same port and
 * proxy table for the containerized stack, where `frontend.Dockerfile` serves
 * the built `frontend/dist` bundle with `vite preview` instead of `vite` —
 * without this block the relative `/api/...` calls would 404 outside the dev
 * server (AGENTS.md §6 forbids hard-coding a host instead).
 */
export default defineConfig({
  root: 'frontend',
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 3000,
    allowedHosts: true,
    proxy,
  },
  // `vite preview` serves the built `frontend/dist` bundle; the container image
  // (`infrastructure/docker/frontend.Dockerfile`) runs it instead of the dev
  // server, so it needs the same host/port/proxy contract — otherwise relative
  // `/api/...` and `/ws/...` calls would 404 outside `vite dev` (AGENTS.md §6).
  preview: {
    host: '0.0.0.0',
    port: 3000,
    allowedHosts: true,
    proxy,
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}', '../apps/web/src/**/*.test.{ts,tsx}'],
    css: false,
  },
});
