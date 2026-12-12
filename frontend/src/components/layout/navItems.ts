import {
  BarChart3,
  FileSignature,
  FileText,
  LayoutDashboard,
  Package,
  Receipt,
  Settings,
  Sparkles,
  Users,
  type LucideIcon,
} from 'lucide-react'

export interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  /** Also active on these path prefixes (e.g. Settings covers /audit-log). */
  alsoActive?: string[]
  /** Only shown when the AI consultant feature is on. */
  consultant?: boolean
}

/** Sidebar order; null marks a divider. */
export const NAV_ITEMS: (NavItem | null)[] = [
  { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/invoices', label: 'Invoices', icon: FileText },
  { to: '/estimates', label: 'Estimates', icon: FileSignature },
  { to: '/expenses', label: 'Expenses', icon: Receipt },
  { to: '/parties', label: 'Parties', icon: Users },
  { to: '/items', label: 'Items', icon: Package },
  null,
  { to: '/reports', label: 'Reports', icon: BarChart3 },
  { to: '/consultant', label: 'Consultant', icon: Sparkles, consultant: true },
  null,
  { to: '/settings', label: 'Settings', icon: Settings, alsoActive: ['/audit-log'] },
]

export function isNavActive(item: NavItem, pathname: string): boolean {
  return [item.to, ...(item.alsoActive ?? [])].some((p) => pathname === p || pathname.startsWith(`${p}/`))
}

export function initials(name: string | undefined, fallback = '?'): string {
  const parts = (name ?? '').trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) return fallback
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase()
}

export const ROLE_LABELS = { owner: 'Owner', admin: 'Admin', member: 'Member' } as const
