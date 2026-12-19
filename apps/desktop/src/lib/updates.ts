import type { Update } from '@tauri-apps/plugin-updater'
import { isTauri } from './engine'

/** Updates come from one of two channels:
 * - `signed`: the Tauri updater, when the build carries an update key (ADR-051);
 * - `release`: otherwise, the project's latest GitHub release, checked by SHA-256 (ADR-057).
 * Builds with neither (local and test builds) report `not_configured` and never contact a server. */
export type UpdateCheck =
  | { state: 'unsupported' } // running in a browser (development)
  | { state: 'not_configured' }
  | { state: 'current' }
  | { state: 'available'; channel: 'signed'; version: string; notes: string | null; update: Update }
  | { state: 'available'; channel: 'release'; version: string; notes: string | null }

type ReleaseCheck =
  | { state: 'not_configured' }
  | { state: 'current' }
  | { state: 'available'; version: string; notes: string | null; asset: string; size: number }

async function checkRelease(): Promise<UpdateCheck> {
  const { invoke } = await import('@tauri-apps/api/core')
  const r = await invoke<ReleaseCheck>('release_check')
  if (r.state !== 'available') return { state: r.state }
  return { state: 'available', channel: 'release', version: r.version, notes: r.notes }
}

export async function checkForUpdate(): Promise<UpdateCheck> {
  if (!isTauri()) return { state: 'unsupported' }
  const { check } = await import('@tauri-apps/plugin-updater')
  let update: Update | null
  try {
    update = await check()
  } catch (err) {
    // The plugin is only registered in builds that carry an updater public key.
    if (/not allowed|not found|plugin/i.test(String(err))) return checkRelease()
    throw err
  }
  if (!update) return { state: 'current' }
  return { state: 'available', channel: 'signed', version: update.version, notes: update.body ?? null, update }
}

/** Release channel: the shell downloads the installer, checks its SHA-256, starts it and quits. */
export async function installRelease(version: string) {
  const { invoke } = await import('@tauri-apps/api/core')
  await invoke('release_install', { version })
}

/** Download, verify the signature, install, then restart. `onProgress` gets 0..1 when the
 * server reports a size. */
export async function installUpdate(update: Update, onProgress: (fraction: number | null) => void) {
  let total = 0
  let done = 0
  await update.downloadAndInstall((e) => {
    if (e.event === 'Started') total = e.data.contentLength ?? 0
    else if (e.event === 'Progress') {
      done += e.data.chunkLength
      onProgress(total ? done / total : null)
    }
  })
  const { relaunch } = await import('@tauri-apps/plugin-process')
  await relaunch()
}
