import { defineConfig } from '@playwright/test'
const python = process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python'
const backendPort = Number(process.env.QRM_BROWSER_BACKEND_PORT || 18133)
const frontendPort = Number(process.env.QRM_BROWSER_FRONTEND_PORT || 18134)
const url = `http://127.0.0.1:${frontendPort}`
const api = `http://127.0.0.1:${backendPort}`

export default defineConfig({
  testDir: './tests',
  use: {
    baseURL: url,
    channel: 'chrome',
    viewport: { width: 1440, height: 960 },
  },
  workers: 1,
  webServer: [
    {
      cwd: '../backend',
      env: { PYTHONUTF8: '1', QRADAR_MODE: 'mock' },
      command: `${python} -m uvicorn browser_app:app --app-dir tests --port ${backendPort}`,
      url: api + '/api/v1/health',
      reuseExistingServer: false,
    },
    {
      command: `npm run dev -- --port ${frontendPort}`,
      url,
      env: { API_PROXY_TARGET: api },
      reuseExistingServer: false,
    },
  ],
})
