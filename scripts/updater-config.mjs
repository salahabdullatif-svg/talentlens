#!/usr/bin/env node
// Writes the Tauri config overlay that turns the updater on (ADR-051).
// Inputs (environment): TAURI_UPDATER_PUBKEY (public key, not secret) and UPDATE_REPO
// (owner/name). Without a public key nothing is written and the build has no updater.
// Usage: node scripts/updater-config.mjs <out.json>   -> prints "enabled" or "disabled"
import { writeFileSync } from 'node:fs'

const out = process.argv[2]
const pubkey = (process.env.TAURI_UPDATER_PUBKEY ?? '').trim()
const repo = (process.env.UPDATE_REPO ?? '').trim()
if (!out) {
  console.error('usage: updater-config.mjs <out.json>')
  process.exit(2)
}
if (!pubkey) {
  console.log('disabled')
  process.exit(0)
}
if (!/^[\w.-]+\/[\w.-]+$/.test(repo)) {
  console.error('UPDATE_REPO must be owner/name')
  process.exit(2)
}
const config = {
  bundle: { createUpdaterArtifacts: true },
  plugins: {
    updater: {
      pubkey,
      endpoints: [`https://github.com/${repo}/releases/latest/download/latest.json`],
      windows: { installMode: 'passive' },
    },
  },
}
writeFileSync(out, JSON.stringify(config, null, 2))
console.log('enabled')
