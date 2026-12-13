import { defineConfig } from '@playwright/test'
import base from './playwright.config'

export default defineConfig({
  testDir: './verification',
  use: base.use,
  outputDir: 'test-results/postgres',
})
