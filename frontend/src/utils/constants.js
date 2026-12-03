import {
  LayoutDashboard, Upload, Sparkles, MessageSquare, GitBranch, Grid3x3,
  FileText, Settings, BookOpen, MessageCircle, HeartPulse, Boxes, Info,
  Users, Filter, Rocket, UsersRound, ScrollText, Server, Bot, Code2, ListTodo, Store, BarChart3, Globe,
} from 'lucide-react'

export const LEVEL_COLORS = {
  FATAL: '#f87171',
  CRITICAL: '#fb923c',
  ERROR: '#f59e0b',
  WARNING: '#fbbf24',
  INFO: '#22d3ee',
}

export const LEVEL_BG = {
  FATAL: 'bg-red-500/15 text-red-300 border-red-500/30',
  CRITICAL: 'bg-orange-500/15 text-orange-300 border-orange-500/30',
  ERROR: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  WARNING: 'bg-yellow-500/15 text-yellow-300 border-yellow-500/30',
  INFO: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
}

export const SERVICES = [
  'auth-service', 'payment-gateway', 'order-service', 'inventory-service',
  'notification-service', 'api-gateway', 'search-service', 'billing-service',
]

export const SERVICE_CATEGORY = {
  'auth-service': 'Authentication',
  'payment-gateway': 'Payment',
  'order-service': 'Database',
  'inventory-service': 'Storage',
  'notification-service': 'Email',
  'api-gateway': 'API',
  'search-service': 'Cache',
  'billing-service': 'Database',
}

export const CATEGORIES = ['Database', 'Authentication', 'API', 'Payment', 'Storage', 'Email', 'Cache']

export const NAV_GROUPS = [
  {
    label: 'Overview',
    items: [
      { id: 'home', label: 'Home', icon: Rocket, path: '/' },
      { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard, path: '/dashboard' },
      { id: 'tasks', label: 'Task centre', icon: ListTodo, path: '/tasks' },
    ],
  },
  {
    label: 'Incidents',
    items: [
      { id: 'upload', label: 'Upload logs', icon: Upload, path: '/upload' },
      { id: 'search', label: 'Advanced search', icon: Filter, path: '/search' },
      { id: 'timeline', label: 'Incident timeline', icon: GitBranch, path: '/timeline' },
      { id: 'heatmap', label: 'Heat map', icon: Grid3x3, path: '/heatmap' },
    ],
  },
  {
    label: 'Intelligence',
    items: [
      { id: 'analysis', label: 'AI analysis', icon: Sparkles, path: '/analysis' },
      { id: 'assistant', label: 'AI Assistant', icon: Bot, path: '/assistant' },
      { id: 'chat', label: 'Incident chat', icon: MessageSquare, path: '/chat' },
      { id: 'knowledge', label: 'Knowledge base', icon: BookOpen, path: '/knowledge-base' },
      { id: 'repositories', label: 'Code intelligence', icon: GitBranch, path: '/repositories' },
      { id: 'data-analysis', label: 'Data analysis', icon: BarChart3, path: '/data-analysis' },
      { id: 'website-builder', label: 'Website builder', icon: Globe, path: '/website-builder' },
      { id: 'coding-projects', label: 'Coding projects', icon: Code2, path: '/coding-projects' },
      { id: 'workspaces', label: 'Collaboration', icon: UsersRound, path: '/workspaces' },
    ],
  },
  {
    label: 'Reports & comms',
    items: [
      { id: 'reports', label: 'Reports', icon: FileText, path: '/reports' },
      { id: 'comms', label: 'Communication center', icon: MessageCircle, path: '/comms' },
    ],
  },
  {
    label: 'Operations',
    items: [
      { id: 'health', label: 'System health', icon: HeartPulse, path: '/system-health' },
      { id: 'infrastructure', label: 'Infrastructure', icon: Server, path: '/infrastructure' },
      { id: 'marketplace', label: 'Plugin marketplace', icon: Store, path: '/marketplace' },
      { id: 'agent-tools', label: 'Agent tools', icon: Bot, path: '/agent-tools', adminOnly: true },
      { id: 'architecture', label: 'Architecture', icon: Boxes, path: '/architecture' },
      { id: 'audit-log', label: 'Audit log', icon: ScrollText, path: '/audit-log', adminOnly: true },
    ],
  },
  {
    label: 'Company',
    items: [
      { id: 'about', label: 'About project', icon: Info, path: '/about' },
      { id: 'team', label: 'Team', icon: Users, path: '/team' },
    ],
  },
  {
    label: 'Platform',
    items: [{ id: 'settings', label: 'Settings', icon: Settings, path: '/settings' }],
  },
]

export const NAV_FLAT = NAV_GROUPS.flatMap((g) => g.items)

export const COMMS_CHANNELS = [
  { id: 'email', label: 'Email' },
  { id: 'slack', label: 'Slack' },
  { id: 'teams', label: 'Microsoft Teams' },
  { id: 'discord', label: 'Discord' },
  { id: 'github', label: 'GitHub Issue' },
  { id: 'jira', label: 'Jira Ticket' },
]
