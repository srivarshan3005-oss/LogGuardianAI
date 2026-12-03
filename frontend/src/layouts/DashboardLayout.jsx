import { useState } from 'react'
import { Outlet, useLocation } from 'react-router-dom'
import Sidebar from '../components/Sidebar'
import Header from '../components/Header'
import { useTheme } from '../hooks/useTheme'
import { NAV_FLAT } from '../utils/constants'

// Title of the current route: exact match, else the longest nav path that prefixes it (e.g. /assistant/:id).
function routeTitle(pathname) {
  const exact = NAV_FLAT.find((n) => n.path === pathname)
  if (exact) return exact.label
  const parents = NAV_FLAT.filter((n) => n.path !== '/' && pathname.startsWith(n.path + '/')).sort((a, b) => b.path.length - a.path.length)
  return parents[0]?.label || ''
}

export default function DashboardLayout() {
  const { theme } = useTheme()
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const title = routeTitle(useLocation().pathname)

  return (
    <div
      className={
        theme === 'dark'
          ? 'min-h-screen w-full bg-[#0F172A] text-slate-100 font-sans flex'
          : 'min-h-screen w-full bg-slate-50 text-slate-900 font-sans flex'
      }
    >
      <Sidebar sidebarOpen={sidebarOpen} onNavigate={() => setSidebarOpen(false)} />

      <div className="flex-1 flex flex-col min-w-0">
        <Header onToggleSidebar={() => setSidebarOpen((o) => !o)} sidebarOpen={sidebarOpen} />
        <main className="flex-1 overflow-y-auto p-6">
          {/* Every page needs exactly one h1. Pages that render their own h1 hide this one (see .page-fallback-title in index.css). */}
          {title && <h1 className="sr-only page-fallback-title">{title}</h1>}
          <Outlet />
        </main>
      </div>
    </div>
  )
}
