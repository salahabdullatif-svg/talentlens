import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { defineConfig, type Plugin } from 'vite'

/**
 * Browser development only: serves the running engine's URL and session token at
 * /__engine, read from the file written by scripts/dev-engine.mjs. Not part of builds;
 * inside the desktop app the Rust shell provides this through the `engine_info` command.
 */
function engineDevBridge(): Plugin {
  const file = process.env.TALENTLENS_ENGINE_FILE ?? resolve(import.meta.dirname, '.engine-dev.json')
  const handler = (req: { url?: string }, res: import('node:http').ServerResponse, next: () => void) => {
    if (req.url !== '/__engine') return next()
    try {
      const body = readFileSync(file, 'utf8')
      res.setHeader('Content-Type', 'application/json')
      res.setHeader('Cache-Control', 'no-store')
      res.end(body)
    } catch {
      res.statusCode = 503
      res.end('{}')
    }
  }
  return {
    name: 'talentlens-engine-dev-bridge',
    apply: 'serve',
    configureServer: (server) => void server.middlewares.use(handler),
    configurePreviewServer: (server) => void server.middlewares.use(handler),
  }
}

export default defineConfig({
  plugins: [react(), tailwindcss(), engineDevBridge()],
  clearScreen: false,
  server: { port: 5173, strictPort: true },
  envPrefix: ['VITE_', 'TAURI_ENV_'],
  build: {
    target: 'es2022',
    sourcemap: false,
  },
})
