import { afterEach, describe, expect, it, vi } from 'vitest'
import { EngineApiError, EngineClient } from './engine'

const client = new EngineClient({ url: 'http://127.0.0.1:9', token: 'tok' })

function mockFetch(status: number, body: unknown) {
  const fn = vi.fn(async () => new Response(JSON.stringify(body), { status }))
  vi.stubGlobal('fetch', fn)
  return fn
}

describe('EngineClient', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('sends the session token and JSON body', async () => {
    const fn = mockFetch(200, { initialized: true, unlocked: true })
    await client.vaultUnlock('pw', true)
    const [url, init] = fn.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('http://127.0.0.1:9/vault/unlock')
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer tok')
    expect(JSON.parse(init.body as string)).toEqual({ password: 'pw', remember: true, username: null })
  })

  it('maps engine errors to EngineApiError with the engine code', async () => {
    mockFetch(401, { error: { code: 'invalid_password', message: 'wrong' } })
    await expect(client.vaultUnlock('x', false)).rejects.toMatchObject({ code: 'invalid_password', status: 401 })
  })

  it('maps validation errors and network failures', async () => {
    mockFetch(422, { detail: [{ msg: 'too short' }] })
    await expect(client.setKey('x')).rejects.toMatchObject({ code: 'invalid_request', message: 'too short' })
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('net') }))
    const err = await client.health().catch((e) => e)
    expect(err).toBeInstanceOf(EngineApiError)
    expect(err.code).toBe('engine_unreachable')
  })
})
