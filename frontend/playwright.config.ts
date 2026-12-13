import { defineConfig } from '@playwright/test'
import { loadEnv } from 'vite'

const env = loadEnv('development', '..', ['FRONTEND_PORT', 'BACKEND_PORT'])
const url = `http://127.0.0.1:${env.FRONTEND_PORT || 5173}`
const api = `http://127.0.0.1:${env.BACKEND_PORT || 8000}`

export default defineConfig({
  testDir: './tests',
  use: {
    baseURL: url,
    channel: 'chrome',
    viewport: { width: 1440, height: 960 },
  },
  webServer: [
    {
      cwd: '../backend',
      env: { PYTHONUTF8: '1' },
      command: process.platform === 'win32' ? '.venv\\Scripts\\python.exe -m app' : '.venv/bin/python -m app',
      url: api + '/api/v1/health',
      reuseExistingServer: true,
    },
    { command: 'npm run dev', url, reuseExistingServer: true },
  ],
})
