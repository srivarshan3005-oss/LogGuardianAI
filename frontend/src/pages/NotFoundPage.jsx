import { Link } from 'react-router-dom'
import { AlertTriangle } from 'lucide-react'
import Card from '../components/Card'
import { useTheme } from '../hooks/useTheme'

export default function NotFoundPage() {
  const { theme } = useTheme()
  return (
    <div
      className={
        (theme === 'dark' ? 'bg-[#0F172A] text-slate-100' : 'bg-slate-50 text-slate-900') +
        ' min-h-screen w-full flex items-center justify-center font-sans'
      }
    >
      <Card className="p-10 text-center max-w-sm">
        <AlertTriangle size={28} className="text-amber-400 mx-auto mb-3" />
        <h1 className="text-lg font-bold text-slate-200 mb-1">404 — Page not found</h1>
        <p className="text-sm text-slate-500 mb-5">The page you're looking for doesn't exist.</p>
        <Link to="/dashboard" className="px-4 py-2 rounded-xl bg-gradient-to-r from-cyan-700 to-indigo-700 text-white text-sm font-semibold inline-block">
          Back to dashboard
        </Link>
      </Card>
    </div>
  )
}
