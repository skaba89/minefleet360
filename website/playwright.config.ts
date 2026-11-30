import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: 'e2e',
  retries: 0,
  use: { baseURL: 'http://127.0.0.1:4329' },
  projects: [
    { name: 'bureau', use: { ...devices['Desktop Chrome'] } },
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
  ],
  webServer: { command: 'npx astro preview --host 127.0.0.1 --port 4329', url: 'http://127.0.0.1:4329/', reuseExistingServer: false },
});
