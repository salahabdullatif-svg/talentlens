import { createContext, useContext, type ReactNode } from 'react'
import type { EngineClient } from './engine'

const Ctx = createContext<EngineClient | null>(null)

export function EngineProvider({ client, children }: { client: EngineClient; children: ReactNode }) {
  return <Ctx.Provider value={client}>{children}</Ctx.Provider>
}

export function useEngine(): EngineClient {
  const c = useContext(Ctx)
  if (!c) throw new Error('useEngine outside EngineProvider')
  return c
}
