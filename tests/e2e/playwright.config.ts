import { defineConfig, devices } from '@playwright/test'
import { existsSync } from 'node:fs'
import { resolve } from 'node:path'

const root = resolve(import.meta.dirname, '../..')
const backend = Number(process.env.E2E_BACKEND_PORT ?? 8210)
const frontend = Number(process.env.E2E_FRONTEND_PORT ?? 3210)
// Apart from `dist`, and without Vite's lock, so that a running LocalMind is not disturbed.
const output = 'node_modules/.e2e-dist'
const venv = ['Scripts/python.exe', 'bin/python']
  .map((path) => resolve(root, 'backend/.venv', path))
  .find(existsSync)

export default defineConfig({
  testDir: './tests',
  // One server and one library for all tests.
  workers: 1,
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: `http://127.0.0.1:${frontend}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    { name: 'setup', testMatch: /first-visit\.setup\.ts/ },
    {
      name: 'desktop',
      dependencies: ['setup'],
      use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 800 } },
    },
    {
      name: 'phone',
      dependencies: ['setup'],
      use: { ...devices['Pixel 7'], viewport: { width: 390, height: 844 } },
    },
  ],
  webServer: [
    {
      command: `"${process.env.E2E_PYTHON ?? venv ?? 'python'}" "${resolve(import.meta.dirname, 'server.py')}" ${backend}`,
      url: `http://127.0.0.1:${backend}/api/v1/health`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      // The production build, as it is delivered.
      command: `npm run build -- --outDir ${output} && node node_modules/vite/bin/vite.js preview --outDir ${output} --bypass-lock`,
      cwd: resolve(root, 'frontend'),
      env: { HOST: '127.0.0.1', BACKEND_PORT: String(backend), FRONTEND_PORT: String(frontend) },
      url: `http://127.0.0.1:${frontend}`,
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
})
