import { defineConfig, devices } from '@playwright/test';

/**
 * Playwright configuration for the NEXUS AGENT OS core user journey tests.
 *
 * Runs deterministically (`workers: 1`, `fullyParallel: false`) because all
 * journeys share the live SQLite WAL backend started by CI (starting from an
 * uninitialized database in Journey 1 through owner setup, pairing, agent CRUD,
 * streaming chat + tool approval, run timeline, approvals inbox, live browser
 * resume, and RTL/LTR switching).
 */

export default defineConfig({
  testDir: './tests/e2e',
  testMatch: /.*\.spec\.ts$/,
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: process.env.CI ? 'github' : 'list',

  use: {
    baseURL: process.env.PLAYWRIGHT_BASE_URL ?? 'http://localhost:3000',
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
    actionTimeout: 10_000,
    navigationTimeout: 30_000,
  },

  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
    {
      name: 'mobile-chrome',
      use: { ...devices['Pixel 5'] },
    },
  ],

  expect: {
    timeout: 10_000,
  },
});
