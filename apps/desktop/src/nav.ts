import {
  BarChart3, Bot, Briefcase, ClipboardCheck, GitCompareArrows, KanbanSquare, LayoutDashboard,
  Search, Settings, ShieldCheck, Sparkles, Users, type LucideIcon,
} from 'lucide-react'
import { ROLE_RANK } from './lib/roles'
import type { Role } from './lib/types'

export interface NavItem {
  key: string
  path: string
  icon: LucideIcon
  milestone?: string // section delivered in this milestone (empty state until then)
  minRole?: Role // hidden below this role (M8); hiring managers see only items marked `hm`
  hm?: boolean
}

export function visibleNav(role: Role | undefined): NavItem[] {
  if (role === 'hiring_manager') return NAV.filter((n) => n.hm)
  return NAV.filter((n) => !n.minRole || ROLE_RANK[role ?? 'admin'] >= ROLE_RANK[n.minRole])
}

export const NAV: NavItem[] = [
  { key: 'dashboard', path: '/', icon: LayoutDashboard, minRole: 'recruiter' },
  { key: 'candidates', path: '/candidates', icon: Users, minRole: 'recruiter' },
  { key: 'search', path: '/search', icon: Search, minRole: 'recruiter' },
  { key: 'jobs', path: '/jobs', icon: Briefcase, hm: true },
  { key: 'matching', path: '/matching', icon: Sparkles, minRole: 'recruiter' },
  { key: 'compare', path: '/compare', icon: GitCompareArrows, minRole: 'recruiter' },
  { key: 'pipeline', path: '/pipeline', icon: KanbanSquare, hm: true },
  { key: 'insights', path: '/insights', icon: BarChart3, minRole: 'recruiter' },
  { key: 'assistant', path: '/assistant', icon: Bot, minRole: 'recruiter' },
  { key: 'review', path: '/review', icon: ClipboardCheck, minRole: 'recruiter' },
  { key: 'privacy', path: '/privacy', icon: ShieldCheck, minRole: 'hr_manager' },
  { key: 'settings', path: '/settings', icon: Settings, hm: true },
]
