import { LayoutDashboard, Users, Activity, GitBranch, Bell, Sparkles } from 'lucide-react'

export const WORKSPACE_TABS = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'members', label: 'Members', icon: Users },
  { id: 'discussions', label: 'Discussions', icon: Activity },
  { id: 'reviews', label: 'Reviews', icon: GitBranch },
  { id: 'activity', label: 'Activity', icon: Activity },
  { id: 'notifications', label: 'Notifications', icon: Bell },
  { id: 'ai', label: 'AI Analysis', icon: Sparkles },
]
