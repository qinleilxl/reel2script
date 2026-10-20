import { defineConfig } from '@playwright/test';

const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
export default defineConfig({
  testDir: '../../tests/e2e',
  // Even invoking Playwright directly requires explicit opt-in.
  testIgnore: process.env.R2S_RUN_E2E === '1' ? [] : ['**/*.spec.ts'],
  timeout: 60000,
  workers: 1,
  use: {
    baseURL: process.env.R2S_BASE_URL ?? 'http://localhost:5173',
    headless: true,
    viewport: { width: 1440, height: 1000 },
    launchOptions: executablePath ? { executablePath } : {},
  },
  reporter: 'list',
});
