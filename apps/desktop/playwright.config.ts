import { defineConfig } from '@playwright/test'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const PORT = 5174
const engineFile = join(tmpdir(), `talentlens-e2e-${process.pid}.json`)
const dataDir = join(tmpdir(), `talentlens-e2e-data-${process.pid}`)

export default defineConfig({
  testDir: 'e2e',
  fullyParallel: false,
  workers: 1,
  reporter: process.env.CI ? 'github' : 'list',
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: 'off',
    ...(process.env.PW_CHROMIUM_PATH ? { launchOptions: { executablePath: process.env.PW_CHROMIUM_PATH } } : {}),
  },
  webServer: [
    {
      command: `node ../../scripts/dev-engine.mjs --fresh --data-dir "${dataDir}" --out "${engineFile}" --origin http://127.0.0.1:${PORT}`,
      wait: { stdout: /\[dev-engine\] ready/ },
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `npx vite --port ${PORT} --strictPort --host 127.0.0.1`,
      url: `http://127.0.0.1:${PORT}`,
      env: { TALENTLENS_ENGINE_FILE: engineFile },
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
})
