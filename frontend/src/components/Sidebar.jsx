import { NavLink } from 'react-router-dom'
import { ShieldAlert } from 'lucide-react'
import { NAV_GROUPS } from '../utils/constants'
import { useTheme } from '../hooks/useTheme'
import { useAuth } from '../hooks/useAuth'

export default function Sidebar({ sidebarOpen, onNavigate }) {
  const { theme } = useTheme()
  const { role } = useAuth()

  // adminOnly nav items (e.g. Audit log) only render for role === 'admin';
  // a group whose items are all filtered out is dropped entirely so it
  // doesn't leave a dangling empty section heading.
  const navGroups = NAV_GROUPS
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => !item.adminOnly || role === 'admin'),
    }))
    .filter((group) => group.items.length > 0)

  return (
    <>
      {sidebarOpen && (
        <div
          className="fixed inset-0 bg-black/50 z-30 md:hidden"
          onClick={onNavigate}
          aria-hidden="true"
        />
      )}

      <aside
        className={
          (theme === 'dark'
            ? 'border-r border-white/10 bg-[#0B1220]/80 backdrop-blur-xl flex flex-col '
            : 'border-r border-white/10 bg-white/90 backdrop-blur-xl flex flex-col ') +
          'w-64 shrink-0 fixed inset-y-0 left-0 z-40 transform transition-transform duration-200 md:static md:z-auto md:translate-x-0 ' +
          (sidebarOpen ? 'translate-x-0' : '-translate-x-full')
        }
      >
        <div className="h-16 flex items-center gap-2.5 px-5 border-b border-white/10">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-cyan-400 to-indigo-600 flex items-center justify-center">
            <ShieldAlert size={18} className="text-white" />
          </div>
          <div>
            <p className="text-sm font-bold text-white leading-none">LogGuardian AI</p>
            <p className="text-[10px] text-slate-500 mt-0.5">Incident Response Platform</p>
          </div>
        </div>

        <nav className="flex-1 px-3 py-4 space-y-4 overflow-y-auto" aria-label="Primary">
          {navGroups.map((group) => (
            <div key={group.label}>
              <p className="px-3 mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                {group.label}
              </p>
              <div className="space-y-1">
                {group.items.map((item) => {
                  const Icon = item.icon
                  return (
                    <NavLink
                      key={item.id}
                      to={item.path}
                      end={item.path === '/'}
                      onClick={onNavigate}
                      className={({ isActive }) =>
                        `w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm font-medium transition-all ${
                          isActive
                            ? 'bg-gradient-to-r from-cyan-500/20 to-indigo-500/20 text-cyan-300 border border-cyan-500/30'
                            : 'text-slate-400 hover:text-slate-100 hover:bg-white/5 border border-transparent'
                        }`
                      }
                    >
                      <Icon size={17} aria-hidden="true" />
                      {item.label}
                    </NavLink>
                  )
                })}
              </div>
            </div>
          ))}
        </nav>

        <div className="p-4 border-t border-white/10">
          <div className="flex items-center gap-2 text-xs text-emerald-400">
            <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 pulse-dot" />
            All systems monitored
          </div>
        </div>
      </aside>
    </>
  )
}
