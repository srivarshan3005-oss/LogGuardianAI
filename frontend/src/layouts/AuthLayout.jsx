import { Outlet } from 'react-router-dom'
import { ShieldAlert } from 'lucide-react'
import { useTheme } from '../hooks/useTheme'

export default function AuthLayout() {
  const { theme } = useTheme()

  return (
    <div
      className={
        theme === 'dark'
          ? 'min-h-screen w-full bg-[#0F172A] text-slate-100 font-sans flex items-center justify-center p-6'
          : 'min-h-screen w-full bg-slate-50 text-slate-900 font-sans flex items-center justify-center p-6'
      }
    >
      <main className="w-full max-w-sm">
        <div className="flex items-center justify-center gap-2.5 mb-8">
          <div className="w-9 h-9 rounded-lg bg-gradient-to-br from-cyan-400 to-indigo-600 flex items-center justify-center">
            <ShieldAlert size={18} className="text-white" />
          </div>
          <div>
            <p className="text-sm font-bold text-white leading-none">LogGuardian AI</p>
            <p className="text-[10px] text-slate-500 mt-0.5">Incident Response Platform</p>
          </div>
        </div>
        <Outlet />
      </main>
    </div>
  )
}
