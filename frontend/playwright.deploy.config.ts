import { defineConfig, devices } from '@playwright/test'
import { realpathSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const project = realpathSync(fileURLToPath(new URL('..', import.meta.url)))
const requestedArtifacts = process.env.FSM_DEPLOY_ARTIFACT_DIR
if (!requestedArtifacts || !process.env.FSM_DEPLOY_ENV_FILE || !process.env.PLAYWRIGHT_BROWSERS_PATH) {
  throw new Error('Set workspace browser paths, FSM_DEPLOY_ARTIFACT_DIR and FSM_DEPLOY_ENV_FILE before deployment acceptance.')
}
const artifacts = realpathSync(requestedArtifacts)
const relative = path.relative(path.join(project, '.artifacts', 'deployment-browser'), artifacts)
if (!relative || relative.startsWith('..') || path.isAbsolute(relative)) {
  throw new Error('Deployment artifacts must be in project/.artifacts/deployment-browser/<run>.')
}
const baseURL = new URL(process.env.FSM_PUBLIC_URL ?? 'http://120.55.181.240:8080')
if (!['http:', 'https:'].includes(baseURL.protocol) || baseURL.username || baseURL.password || baseURL.search || baseURL.hash || baseURL.pathname !== '/') {
  throw new Error('FSM_PUBLIC_URL must be an HTTP(S) origin without credentials or path.')
}
const channel = process.env.FSM_E2E_BROWSER_CHANNEL
if (channel && !['chrome', 'msedge'].includes(channel)) {
  throw new Error('FSM_E2E_BROWSER_CHANNEL supports chrome or msedge only.')
}
const accessMode = process.env.FSM_DEPLOY_ACCESS_MODE ?? 'public'
if (!['public', 'ssh-tunnel'].includes(accessMode)) {
  throw new Error('FSM_DEPLOY_ACCESS_MODE supports public or ssh-tunnel only.')
}

export default defineConfig({
  testDir: './tests',
  testMatch: 'deployment.spec.ts',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: true,
  metadata: { accessMode, origin: baseURL.origin },
  timeout: 90_000,
  expect: { timeout: 12_000 },
  outputDir: path.join(artifacts, 'results'),
  reporter: [
    ['list'],
    // HTML includes successful action titles (e.g. fill values) even with
    // traces disabled. Keep the deployment report free of login parameters.
    ['json', { outputFile: path.join(artifacts, 'results.json') }],
  ],
  use: {
    ...devices['Desktop Chrome'],
    baseURL: baseURL.origin,
    viewport: { width: 1440, height: 1000 },
    channel,
    // Keep production credentials/cookies out of browser recording artifacts.
    trace: 'off',
    screenshot: 'off',
    video: 'off',
    serviceWorkers: 'block',
    actionTimeout: 15_000,
    navigationTimeout: 25_000,
  },
  projects: [{ name: 'deployment-chromium' }],
})
