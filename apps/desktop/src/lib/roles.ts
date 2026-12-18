import { useQuery } from '@tanstack/react-query'
import { useEngine } from './engine-context'
import type { Me, Role } from './types'

/** Role order (M8). The engine enforces every rule; the UI only hides what a role cannot use. */
export const ROLE_RANK: Record<Role, number> = { hiring_manager: 0, recruiter: 1, hr_manager: 2, admin: 3 }
export const ROLES: Role[] = ['admin', 'hr_manager', 'recruiter', 'hiring_manager']

export function atLeast(role: Role | undefined, minimum: Role): boolean {
  return ROLE_RANK[role ?? 'admin'] >= ROLE_RANK[minimum]
}

/** The signed-in person and role. Single-user mode answers role "admin". */
export function useMe(): Me | undefined {
  const engine = useEngine()
  return useQuery({ queryKey: ['me'], queryFn: engine.me, staleTime: 30_000 }).data
}
