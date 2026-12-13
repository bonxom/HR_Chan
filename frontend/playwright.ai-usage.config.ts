import { defineConfig } from '@playwright/test';
import base from './playwright.config';

const baseURL = process.env.E2E_BASE_URL ?? 'http://127.0.0.1:5177';
export default defineConfig({
  ...base,
  testMatch: 'ai-usage.spec.ts',
  globalSetup: './tests/e2e/ai-usage-setup.ts',
  use: { ...base.use, baseURL, viewport: { width: 1440, height: 1000 } },
  webServer: {
    command: process.env.E2E_DEV_COMMAND ?? 'pnpm exec vite --host 127.0.0.1 --port 5177',
    url: baseURL, reuseExistingServer: false, timeout: 30000,
  },
});
