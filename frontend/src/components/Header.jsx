import { useState, useRef, useEffect } from 'react'
import { useLocation, useNavigate, Link } from 'react-router-dom'
import { Menu, ChevronRight, Search, Bell, LogOut, UserCog } from 'lucide-react'
import { NAV_FLAT } from '../utils/constants'
import { useTheme } from '../hooks/useTheme'
import { useAuth } from '../hooks/useAuth'
import { useToast } from '../hooks/useToast'
import { useNotificationContext } from '../hooks/useNotificationContext'
import { LEVEL_COLORS } from '../utils/constants'
import { formatTime } from '../utils/formatters'
import Avatar from './Avatar'

export default function Header({ onToggleSidebar, sidebarOpen }) {
  const { theme } = useTheme()
  const { user, logout } = useAuth()
  const toast = useToast()
  const navigate = useNavigate()
  const location = useLocation()
  const [clock, setClock] = useState(new Date())
  const [notifOpen, setNotifOpen] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const notifRef = useRef(null)
  const menuRef = useRef(null)

  const { notifications, unreadCount, markAllRead } = useNotificationContext()

  const currentLabel = NAV_FLAT.find((n) => n.path === location.pathname)?.label || ''

  useEffect(() => {
    const t = setInterval(() => setClock(new Date()), 1000)
    return () => clearInterval(t)
  }, [])

  useEffect(() => {
    if (!notifOpen && !menuOpen) return
    const handler = (e) => {
      if (notifOpen && notifRef.current && !notifRef.current.contains(e.target)) setNotifOpen(false)
      if (menuOpen && menuRef.current && !menuRef.current.contains(e.target)) setMenuOpen(false)
    }
    const escHandler = (e) => {
      if (e.key === 'Escape') {
        setNotifOpen(false)
        setMenuOpen(false)
      }
    }
    document.addEventListener('mousedown', handler)
    document.addEventListener('keydown', escHandler)
    return () => {
      document.removeEventListener('mousedown', handler)
      document.removeEventListener('keydown', escHandler)
    }
  }, [notifOpen, menuOpen])

  return (
    <header
      className={
        theme === 'dark'
          ? 'h-16 border-b border-white/10 bg-[#0B1220]/60 backdrop-blur-xl flex items-center gap-3 px-4 md:px-6'
          : 'h-16 border-b border-white/10 bg-white/80 backdrop-blur-xl flex items-center gap-3 px-4 md:px-6'
      }
    >
      <button
        onClick={onToggleSidebar}
        aria-label="Toggle navigation menu"
        aria-expanded={sidebarOpen}
        className="p-2 -ml-1 rounded-lg hover:bg-white/5 text-slate-400 md:hidden"
      >
        <Menu size={19} aria-hidden="true" />
      </button>

      <div className="hidden sm:flex items-center gap-1.5 text-xs text-slate-500">
        <span>LogGuardian</span>
        <ChevronRight size={12} aria-hidden="true" />
        <span className="text-slate-300 font-medium capitalize">{currentLabel}</span>
      </div>
      <span className="sm:hidden text-slate-300 font-medium text-sm capitalize truncate">{currentLabel}</span>

      <div className="flex-1 max-w-md ml-2 md:ml-4 relative hidden sm:block">
        <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" aria-hidden="true" />
        <input
          aria-label="Search logs, incidents, services"
          placeholder="Search logs, incidents, services..."
          className="w-full bg-white/5 border border-white/10 rounded-xl pl-9 pr-3 py-2 text-sm text-slate-200 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-cyan-500/40"
        />
      </div>

      <div className="ml-auto flex items-center gap-4">
        <span className="mono text-xs text-slate-400 hidden md:block">{clock.toLocaleTimeString()}</span>

        <div className="relative" ref={notifRef}>
          <button
            onClick={() => setNotifOpen((o) => !o)}
            aria-label={`Notifications${unreadCount > 0 ? `, ${unreadCount} unread` : ''}`}
            aria-expanded={notifOpen}
            className="relative p-2 rounded-lg hover:bg-white/5 text-slate-400"
          >
            <Bell size={17} aria-hidden="true" />
            {unreadCount > 0 && (
              <span className="absolute top-1 right-1 min-w-[14px] h-[14px] px-[3px] rounded-full bg-red-700 text-white text-[9px] font-bold flex items-center justify-center">
                {unreadCount > 9 ? '9+' : unreadCount}
              </span>
            )}
          </button>

          {notifOpen && (
            <div
              role="menu"
              className={
                theme === 'dark'
                  ? 'absolute right-0 mt-2 w-80 rounded-2xl border border-white/10 bg-[#0B1220] shadow-2xl z-50 slide-in overflow-hidden'
                  : 'absolute right-0 mt-2 w-80 rounded-2xl border border-white/10 bg-white shadow-2xl z-50 slide-in overflow-hidden'
              }
            >
              <div className="flex items-center justify-between px-4 py-3 border-b border-white/10">
                <p className="text-sm font-semibold text-slate-200">Notifications</p>
                {unreadCount > 0 && (
                  <button onClick={markAllRead} className="text-[11px] text-cyan-400 hover:underline">
                    Mark all read
                  </button>
                )}
              </div>
              <div className="max-h-80 overflow-y-auto">
                {notifications.length === 0 && (
                  <p className="text-xs text-slate-500 px-4 py-8 text-center">
                    No notifications yet — critical and fatal incidents will appear here in real time.
                  </p>
                )}
                {notifications.map((n) => (
                  <div key={n.id} className={`px-4 py-3 border-b border-white/5 flex gap-2.5 ${!n.read ? 'bg-cyan-500/5' : ''}`}>
                    <span className="mt-1 w-1.5 h-1.5 rounded-full shrink-0" style={{ background: LEVEL_COLORS[n.level] }} />
                    <div className="min-w-0">
                      <p className="text-xs text-slate-300 leading-snug">{n.message}</p>
                      <p className="text-[10px] text-slate-500 mt-0.5">
                        {n.service} · {formatTime(n.time)}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        <div className="relative pl-3 border-l border-white/10" ref={menuRef}>
          <button
            onClick={() => setMenuOpen((o) => !o)}
            aria-expanded={menuOpen}
            className="flex items-center gap-2 rounded-lg hover:bg-white/5 p-1 pr-2"
          >
            <Avatar user={user} size="sm" />
            {/* Name = visible text on wide screens (WCAG 2.5.3); on narrow screens the text is hidden, so name it. */}
            <span className="sr-only md:hidden">Account menu</span>
            <div className="hidden md:block text-left">
              <p className="text-xs font-semibold text-slate-200 leading-none">
                {user?.display_name || user?.username || '...'}
              </p>
              <p className="text-[10px] text-slate-500 mt-0.5 capitalize">{user?.role}</p>
            </div>
          </button>

          {menuOpen && (
            <div
              role="menu"
              className={
                theme === 'dark'
                  ? 'absolute right-0 mt-2 w-48 rounded-2xl border border-white/10 bg-[#0B1220] shadow-2xl z-50 slide-in overflow-hidden py-1.5'
                  : 'absolute right-0 mt-2 w-48 rounded-2xl border border-white/10 bg-white shadow-2xl z-50 slide-in overflow-hidden py-1.5'
              }
            >
              <Link
                to="/edit-profile"
                role="menuitem"
                onClick={() => setMenuOpen(false)}
                className="flex items-center gap-2.5 px-3.5 py-2 text-xs text-slate-300 hover:bg-white/5"
              >
                <UserCog size={14} /> Edit profile
              </Link>
              <button
                role="menuitem"
                onClick={() => {
                  setMenuOpen(false)
                  logout()
                  toast.info("You've been signed out.")
                  navigate('/login', { replace: true })
                }}
                className="flex items-center gap-2.5 px-3.5 py-2 text-xs text-red-400 hover:bg-red-500/10 w-full text-left"
              >
                <LogOut size={14} /> Log out
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  )
}
