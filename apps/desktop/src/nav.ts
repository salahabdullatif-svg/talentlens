import {
  BarChart3, Bot, Briefcase, ClipboardCheck, GitCompareArrows, KanbanSquare, LayoutDashboard,
  Search, Settings, Sparkles, Users, type LucideIcon,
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
  { key: 'jobs', path: '/jobs', icon: Briefcase, milestone: 'M3' },
  { key: 'matching', path: '/matching', icon: Sparkles, milestone: 'M3' },
  { key: 'compare', path: '/compare', icon: GitCompareArrows, milestone: 'M4' },
  { key: 'pipeline', path: '/pipeline', icon: KanbanSquare, milestone: 'M5' },
  { key: 'insights', path: '/insights', icon: BarChart3, milestone: 'M4' },
  { key: 'assistant', path: '/assistant', icon: Bot, milestone: 'M5' },
  { key: 'review', path: '/review', icon: ClipboardCheck },
  { key: 'settings', path: '/settings', icon: Settings },
]
