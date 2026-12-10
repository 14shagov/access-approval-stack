import { defineConfig } from '@playwright/test';
import { stand } from './stand.js';

export default defineConfig({
  testDir: '.',
  workers: 1,
  retries: 0,
  timeout: 240_000,
  expect: { timeout: 15_000 },
  outputDir: stand.results,
  reporter: 'list',
  use: {
    browserName: 'chromium',
    trace: 'off',
    video: 'off',
    screenshot: 'off',
  },
});
