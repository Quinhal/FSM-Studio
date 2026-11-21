import { defineConfig, devices } from '@playwright/test'
import path from 'node:path'
import { realpathSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

// The PowerShell runner owns all servers, their isolated storage and cleanup.
// Never silently reuse a developer's server or Playwright's system cache.
if (!process.env.FSM_E2E_ARTIFACT_DIR || !process.env.PLAYWRIGHT_BROWSERS_PATH) {
  throw new Error('Run npm --prefix frontend run test:e2e through the isolated runner.')
}
const project = realpathSync(fileURLToPath(new URL('..', import.meta.url)))
const artifacts = realpathSync(process.env.FSM_E2E_ARTIFACT_DIR)
const relative = path.relative(path.join(project, '.artifacts', 'e2e'), artifacts)
if (!relative || relative.startsWith('..') || path.isAbsolute(relative)) {
  throw new Error('E2E artifacts must resolve to a run folder inside project/.artifacts/e2e.')
}
const channel = process.env.FSM_E2E_BROWSER_CHANNEL
if (channel && !['chrome', 'msedge'].includes(channel)) {
  throw new Error('FSM_E2E_BROWSER_CHANNEL supports only chrome or msedge; omit for pinned Chromium.')
}

export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: true,
  timeout: 45_000,
  expect: { timeout: 8_000 },
  outputDir: path.join(artifacts, 'results'),
  reporter: [
    ['list'],
    ['html', { outputFolder: path.join(artifacts, 'report'), open: 'never' }],
    ['json', { outputFile: path.join(artifacts, 'results.json') }],
  ],
  use: {
    ...devices['Desktop Chrome'],
    baseURL: `http://127.0.0.1:${process.env.FSM_E2E_HTTP_PORT ?? '18765'}`,
    viewport: { width: 1440, height: 1000 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    actionTimeout: 10_000,
    navigationTimeout: 15_000,
    serviceWorkers: 'block',
    channel,
  },
  projects: [{ name: 'chromium' }],
})
