import { useState } from 'react'
import { Outlet } from 'react-router-dom'
import Sidebar from '../components/Sidebar'
import Header from '../components/Header'
import { useTheme } from '../hooks/useTheme'

export default function DashboardLayout() {
  const { theme } = useTheme()
  const [sidebarOpen, setSidebarOpen] = useState(false)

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
          <Outlet />
        </main>
      </div>
    </div>
  )
}
