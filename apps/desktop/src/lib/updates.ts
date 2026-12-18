import type { Update } from '@tauri-apps/plugin-updater'
import { isTauri } from './engine'

/** Signed updates through the Tauri updater (ADR-051). Builds without an updater
 * configuration (local and test builds) report `not_configured` and never contact a server. */
export type UpdateCheck =
  | { state: 'unsupported' } // running in a browser (development)
  | { state: 'not_configured' }
  | { state: 'current' }
  | { state: 'available'; version: string; notes: string | null; update: Update }

export async function checkForUpdate(): Promise<UpdateCheck> {
  if (!isTauri()) return { state: 'unsupported' }
  const { check } = await import('@tauri-apps/plugin-updater')
  let update: Update | null
  try {
    update = await check()
  } catch (err) {
    // The plugin is only registered in builds that carry an updater public key.
    if (/not allowed|not found|plugin/i.test(String(err))) return { state: 'not_configured' }
    throw err
  }
  if (!update) return { state: 'current' }
  return { state: 'available', version: update.version, notes: update.body ?? null, update }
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
