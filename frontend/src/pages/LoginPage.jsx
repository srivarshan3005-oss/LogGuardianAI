import { useState, useRef } from 'react'
import { useNavigate, useLocation, Link } from 'react-router-dom'
import { Loader2, LogIn } from 'lucide-react'
import Card from '../components/Card'
import PasswordInput from '../components/PasswordInput'
import { useAuth } from '../hooks/useAuth'

export default function LoginPage() {
  const { login, loading, authError } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [remember, setRemember] = useState(true)
  const submittingRef = useRef(false) // belt-and-braces guard against double submit (Enter + click racing)

  const from = location.state?.from?.pathname || '/dashboard'

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (submittingRef.current || loading) return
    submittingRef.current = true
    try {
      const ok = await login(username, password, remember)
      if (ok) navigate(from, { replace: true })
    } finally {
      submittingRef.current = false
    }
  }

  return (
    <Card className="p-8 slide-in">
      <h1 className="text-lg font-bold text-white mb-1">Sign in</h1>
      <p className="text-sm text-slate-500 mb-6">Access your incident response dashboard.</p>

      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        <div>
          <label htmlFor="username" className="text-xs text-slate-400 mb-1.5 block">
            Username
          </label>
          <input
            id="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            autoFocus
            required
            minLength={3}
            className="w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2.5 text-sm text-slate-200 focus:outline-none focus:ring-2 focus:ring-cyan-500/40"
          />
        </div>
        <div>
          <div className="flex items-center justify-between mb-1.5">
            <label htmlFor="password" className="text-xs text-slate-400">
              Password
            </label>
            <Link to="/forgot-password" className="text-[11px] text-cyan-400 hover:text-cyan-300">
              Forgot password?
            </Link>
          </div>
          <PasswordInput
            id="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            required
            minLength={8}
          />
        </div>

        <label className="flex items-center gap-2 text-xs text-slate-400 select-none cursor-pointer">
          <input
            type="checkbox"
            checked={remember}
            onChange={(e) => setRemember(e.target.checked)}
            className="w-3.5 h-3.5 rounded border-white/20 bg-white/5 accent-cyan-500"
          />
          Remember me on this device
        </label>

        {authError && (
          <p role="alert" className="text-xs text-red-400 bg-red-500/10 border border-red-500/20 rounded-lg px-3 py-2">
            {authError}
          </p>
        )}

        <button
          type="submit"
          disabled={loading}
          className="w-full flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-r from-cyan-500 to-indigo-600 text-white text-sm font-semibold disabled:opacity-60 transition-opacity"
        >
          {loading ? <Loader2 size={15} className="animate-spin" /> : <LogIn size={15} />}
          {loading ? 'Signing in...' : 'Sign in'}
        </button>

        <p className="text-xs text-slate-500 text-center pt-1">
          New here?{' '}
          <Link to="/register" className="text-cyan-400 hover:text-cyan-300 font-medium">
            Create an account
          </Link>
        </p>
      </form>
    </Card>
  )
}
