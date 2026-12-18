import {
  BarChart3, Bot, Briefcase, ClipboardCheck, GitCompareArrows, KanbanSquare, LayoutDashboard,
  Search, Settings, ShieldCheck, Sparkles, Users, type LucideIcon,
} from 'lucide-react'

export interface NavItem {
  key: string
  path: string
  icon: LucideIcon
  milestone?: string // section delivered in this milestone (empty state until then)
}

export const NAV: NavItem[] = [
  { key: 'dashboard', path: '/', icon: LayoutDashboard },
  { key: 'candidates', path: '/candidates', icon: Users },
  { key: 'search', path: '/search', icon: Search },
  { key: 'jobs', path: '/jobs', icon: Briefcase },
  { key: 'matching', path: '/matching', icon: Sparkles },
  { key: 'compare', path: '/compare', icon: GitCompareArrows },
  { key: 'pipeline', path: '/pipeline', icon: KanbanSquare },
  { key: 'insights', path: '/insights', icon: BarChart3 },
  { key: 'assistant', path: '/assistant', icon: Bot },
  { key: 'review', path: '/review', icon: ClipboardCheck },
  { key: 'privacy', path: '/privacy', icon: ShieldCheck },
  { key: 'settings', path: '/settings', icon: Settings },
]
