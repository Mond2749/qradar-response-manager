import { defineConfig } from '@playwright/test'

const python = process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python'
const baseURL = 'http://127.0.0.1:18132'

export default defineConfig({
  testDir: './workflow',
  outputDir: 'test-results/workflow',
  use: { baseURL, channel: 'chrome', viewport: { width: 1440, height: 900 } },
  workers: 1,
  webServer: [
    {
      cwd: '../backend', command: python + ' -m uvicorn browser_app:app --app-dir tests --port 18131',
      url: 'http://127.0.0.1:18131/api/v1/health', env: { PYTHONUTF8: '1' },
    },
    {
      command: 'npm run dev -- --port 18132', url: baseURL,
      env: { API_PROXY_TARGET: 'http://127.0.0.1:18131' },
    },
  ],
})
