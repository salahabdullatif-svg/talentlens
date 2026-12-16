#!/usr/bin/env node
// Starts the engine for browser development / e2e tests and writes its connection file.
//   node scripts/dev-engine.mjs [--data-dir DIR] [--out FILE] [--origin URL ...]
// Uses an in-memory keychain: secrets entered during development vanish on exit.
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { existsSync, mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const args = process.argv.slice(2)
const opt = (name, fallback) => {
  const i = args.indexOf(name)
  return i >= 0 ? args[i + 1] : fallback
}
const origins = args.flatMap((a, i) => (a === '--origin' ? [args[i + 1]] : []))
const dataDir = resolve(opt('--data-dir', join(root, '.dev-data')))
const outFile = resolve(opt('--out', join(root, 'apps/desktop/.engine-dev.json')))
if (args.includes('--fresh')) rmSync(dataDir, { recursive: true, force: true })
mkdirSync(dataDir, { recursive: true })

const venvPython = join(root, 'engine/.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
const python = process.env.TALENTLENS_PYTHON ?? (existsSync(venvPython) ? venvPython : 'python3')
const token = randomBytes(32).toString('base64url')

const child = spawn(python, ['-m', 'talentlens_engine'], { stdio: ['pipe', 'pipe', 'inherit'] })
child.stdin.write(
  JSON.stringify({
    token,
    data_dir: dataDir,
    keyring: 'memory',
    allowed_origins: origins.length ? origins : ['http://localhost:5173', 'http://127.0.0.1:5173'],
  }) + '\n',
)

const rl = createInterface({ input: child.stdout })
rl.once('line', (line) => {
  const msg = JSON.parse(line)
  if (msg.event !== 'ready') {
    console.error('engine failed to start:', line)
    process.exit(1)
  }
  writeFileSync(outFile, JSON.stringify({ url: `http://127.0.0.1:${msg.port}`, token }))
  console.log(`[dev-engine] ready on 127.0.0.1:${msg.port} (data: ${dataDir})`)
})

const stop = () => {
  rmSync(outFile, { force: true })
  child.stdin.end()
  child.kill()
  process.exit(0)
}
process.on('SIGINT', stop)
process.on('SIGTERM', stop)
child.on('exit', (code) => {
  rmSync(outFile, { force: true })
  process.exit(code ?? 1)
})
