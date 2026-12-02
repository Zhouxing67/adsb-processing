import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests/state-browser', workers: 1, timeout: 15_000,
  use: {
    baseURL: 'http://127.0.0.1:8893',
    channel: process.platform === 'win32' ? 'msedge' : undefined,
    headless: true, trace: 'retain-on-failure',
  },
  webServer: {
    command: 'pnpm exec vite --host 127.0.0.1 --port 8893 --strictPort',
    url: 'http://127.0.0.1:8893/tests/state-browser/harness.html',
    reuseExistingServer: false,
  },
});
