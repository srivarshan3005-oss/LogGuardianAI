import { useState, useRef } from 'react'
import { useNavigate, Link } from 'react-router-dom'
import { Loader2, UserPlus } from 'lucide-react'
import Card from '../components/Card'
import PasswordInput from '../components/PasswordInput'
import PasswordStrengthMeter from '../components/PasswordStrengthMeter'
import { getPasswordRequirementError } from '../utils/passwordStrength'
import { USERNAME_RE, EMAIL_RE } from '../utils/validators'
import { useAuth } from '../hooks/useAuth'

export default function RegisterPage() {
  const { register, loading, authError } = useAuth()
  const navigate = useNavigate()
  const submittingRef = useRef(false)

  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [remember, setRemember] = useState(true)
  const [touched, setTouched] = useState({})
  const [formError, setFormError] = useState(null)

  const errors = {
    username: username && !USERNAME_RE.test(username)
      ? '3-32 characters: letters, numbers, . _ or - only.'
      : null,
    email: email && !EMAIL_RE.test(email) ? 'Enter a valid email address.' : null,
    password: password ? getPasswordRequirementError(password) : null,
    confirmPassword: confirmPassword && confirmPassword !== password ? "Passwords don't match." : null,
  }

  const isValid =
    USERNAME_RE.test(username) &&
    EMAIL_RE.test(email) &&
    !getPasswordRequirementError(password) &&
    confirmPassword === password

  const handleSubmit = async (e) => {
    e.preventDefault()
    setTouched({ username: true, email: true, password: true, confirmPassword: true })
    setFormError(null)

    if (submittingRef.current || loading) return
    if (!isValid) {
      setFormError('Please fix the highlighted fields before continuing.')
      return
    }

    submittingRef.current = true
    try {
      const ok = await register(username, email, password, remember)
      if (ok) navigate('/dashboard', { replace: true })
    } finally {
      submittingRef.current = false
    }
  }

  const fieldClasses = (hasError) =>
    `w-full bg-white/5 border rounded-lg px-3 py-2.5 text-sm text-slate-200 focus:outline-none focus:ring-2 ${
      hasError ? 'border-red-500/50 focus:ring-red-500/40' : 'border-white/10 focus:ring-cyan-500/40'
    }`

  return (
    <Card className="p-8 slide-in">
      <h1 className="text-lg font-bold text-white mb-1">Create your account</h1>
      <p className="text-sm text-slate-500 mb-6">Get your own login to the incident response dashboard.</p>

      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        <div>
          <label htmlFor="reg-username" className="text-xs text-slate-400 mb-1.5 block">
            Username
          </label>
          <input
            id="reg-username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            onBlur={() => setTouched((t) => ({ ...t, username: true }))}
            autoComplete="username"
            autoFocus
            required
            aria-invalid={Boolean(touched.username && errors.username)}
            aria-describedby="reg-username-error"
            className={fieldClasses(touched.username && errors.username)}
          />
          {touched.username && errors.username && (
            <p id="reg-username-error" className="text-[11px] text-red-400 mt-1">{errors.username}</p>
          )}
        </div>

        <div>
          <label htmlFor="reg-email" className="text-xs text-slate-400 mb-1.5 block">
            Email
          </label>
          <input
            id="reg-email"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            onBlur={() => setTouched((t) => ({ ...t, email: true }))}
            autoComplete="email"
            required
            aria-invalid={Boolean(touched.email && errors.email)}
            aria-describedby="reg-email-error"
            className={fieldClasses(touched.email && errors.email)}
          />
          {touched.email && errors.email && (
            <p id="reg-email-error" className="text-[11px] text-red-400 mt-1">{errors.email}</p>
          )}
        </div>

        <div>
          <label htmlFor="reg-password" className="text-xs text-slate-400 mb-1.5 block">
            Password
          </label>
          <PasswordInput
            id="reg-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            onBlur={() => setTouched((t) => ({ ...t, password: true }))}
            autoComplete="new-password"
            required
            minLength={8}
            hasError={Boolean(touched.password && errors.password)}
            aria-invalid={Boolean(touched.password && errors.password)}
            aria-describedby="reg-password-error reg-password-hint"
          />
          <PasswordStrengthMeter password={password} />
          {touched.password && errors.password ? (
            <p id="reg-password-error" className="text-[11px] text-red-400 mt-1">{errors.password}</p>
          ) : (
            <p id="reg-password-hint" className="text-[11px] text-slate-500 mt-1">
              At least 8 characters, with upper &amp; lowercase letters and a number.
            </p>
          )}
        </div>

        <div>
          <label htmlFor="reg-confirm" className="text-xs text-slate-400 mb-1.5 block">
            Confirm password
          </label>
          <PasswordInput
            id="reg-confirm"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            onBlur={() => setTouched((t) => ({ ...t, confirmPassword: true }))}
            autoComplete="new-password"
            required
            hasError={Boolean(touched.confirmPassword && errors.confirmPassword)}
            aria-invalid={Boolean(touched.confirmPassword && errors.confirmPassword)}
            aria-describedby="reg-confirm-error"
          />
          {touched.confirmPassword && errors.confirmPassword && (
            <p id="reg-confirm-error" className="text-[11px] text-red-400 mt-1">{errors.confirmPassword}</p>
          )}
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

        {(formError || authError) && (
          <p role="alert" className="text-xs text-red-400 bg-red-500/10 border border-red-500/20 rounded-lg px-3 py-2">
            {authError || formError}
          </p>
        )}

        <button
          type="submit"
          disabled={loading}
          className="w-full flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-r from-cyan-700 to-indigo-700 text-white text-sm font-semibold disabled:opacity-60 transition-opacity"
        >
          {loading ? <Loader2 size={15} className="animate-spin" /> : <UserPlus size={15} />}
          {loading ? 'Creating account...' : 'Create account'}
        </button>

        <p className="text-xs text-slate-500 text-center pt-1">
          Already have an account?{' '}
          <Link to="/login" className="text-cyan-400 hover:text-cyan-300 font-medium">
            Sign in
          </Link>
        </p>
      </form>
    </Card>
  )
}
