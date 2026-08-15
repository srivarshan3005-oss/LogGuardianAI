import { useState, useRef, useEffect } from 'react'
import { useNavigate, useSearchParams, Link } from 'react-router-dom'
import { Loader2, KeyRound, CheckCircle2 } from 'lucide-react'
import Card from '../components/Card'
import PasswordInput from '../components/PasswordInput'
import PasswordStrengthMeter from '../components/PasswordStrengthMeter'
import { getPasswordRequirementError } from '../utils/passwordStrength'
import * as authService from '../services/authService'

export default function ResetPasswordPage() {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const token = searchParams.get('token') || ''

  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [touched, setTouched] = useState({})
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [done, setDone] = useState(false)
  const submittingRef = useRef(false)
  const redirectTimeoutRef = useRef(null)

  useEffect(() => {
    // If the user navigates away during the 2.5s post-success delay below,
    // this clears the pending redirect instead of calling navigate() on an
    // unmounted page (which would otherwise fire an unexpected navigation
    // on top of wherever the user has since gone).
    return () => {
      if (redirectTimeoutRef.current) clearTimeout(redirectTimeoutRef.current)
    }
  }, [])

  const passwordError = password ? getPasswordRequirementError(password) : null
  const confirmError = confirmPassword && confirmPassword !== password ? "Passwords don't match." : null
  const isValid = !getPasswordRequirementError(password) && confirmPassword === password && token

  const handleSubmit = async (e) => {
    e.preventDefault()
    setTouched({ password: true, confirmPassword: true })
    setError(null)
    if (submittingRef.current || loading) return

    if (!token) {
      setError('This reset link is missing its token. Request a new one from the Forgot Password page.')
      return
    }
    if (!isValid) return

    submittingRef.current = true
    setLoading(true)
    try {
      await authService.resetPassword(token, password)
      setDone(true)
      redirectTimeoutRef.current = setTimeout(() => navigate('/login', { replace: true }), 2500)
    } catch (err) {
      setError(err.message || 'Could not reset your password. The link may have expired.')
    } finally {
      setLoading(false)
      submittingRef.current = false
    }
  }

  if (done) {
    return (
      <Card className="p-8 slide-in text-center">
        <div className="w-11 h-11 rounded-xl bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center mb-4 mx-auto">
          <CheckCircle2 size={20} className="text-emerald-400" />
        </div>
        <h1 className="text-lg font-bold text-white mb-1">Password reset</h1>
        <p className="text-sm text-slate-400">Redirecting you to sign in...</p>
      </Card>
    )
  }

  return (
    <Card className="p-8 slide-in">
      <h1 className="text-lg font-bold text-white mb-1">Reset your password</h1>
      <p className="text-sm text-slate-500 mb-6">Choose a new password for your account.</p>

      {!token && (
        <p role="alert" className="text-xs text-amber-300 bg-amber-500/10 border border-amber-500/20 rounded-lg px-3 py-2 mb-4">
          No reset token found in this link. Go back to{' '}
          <Link to="/forgot-password" className="underline">Forgot Password</Link> to request a new one.
        </p>
      )}

      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        <div>
          <label htmlFor="rp-password" className="text-xs text-slate-400 mb-1.5 block">
            New password
          </label>
          <PasswordInput
            id="rp-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            onBlur={() => setTouched((t) => ({ ...t, password: true }))}
            autoComplete="new-password"
            required
            hasError={Boolean(touched.password && passwordError)}
            aria-invalid={Boolean(touched.password && passwordError)}
            aria-describedby="rp-password-error"
          />
          <PasswordStrengthMeter password={password} />
          {touched.password && passwordError && (
            <p id="rp-password-error" className="text-[11px] text-red-400 mt-1">{passwordError}</p>
          )}
        </div>

        <div>
          <label htmlFor="rp-confirm" className="text-xs text-slate-400 mb-1.5 block">
            Confirm new password
          </label>
          <PasswordInput
            id="rp-confirm"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            onBlur={() => setTouched((t) => ({ ...t, confirmPassword: true }))}
            autoComplete="new-password"
            required
            hasError={Boolean(touched.confirmPassword && confirmError)}
            aria-invalid={Boolean(touched.confirmPassword && confirmError)}
            aria-describedby="rp-confirm-error"
          />
          {touched.confirmPassword && confirmError && (
            <p id="rp-confirm-error" className="text-[11px] text-red-400 mt-1">{confirmError}</p>
          )}
        </div>

        {error && (
          <p role="alert" className="text-xs text-red-400 bg-red-500/10 border border-red-500/20 rounded-lg px-3 py-2">
            {error}
          </p>
        )}

        <button
          type="submit"
          disabled={loading || !token}
          className="w-full flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-r from-cyan-500 to-indigo-600 text-white text-sm font-semibold disabled:opacity-60 transition-opacity"
        >
          {loading ? <Loader2 size={15} className="animate-spin" /> : <KeyRound size={15} />}
          {loading ? 'Resetting...' : 'Reset password'}
        </button>
      </form>
    </Card>
  )
}
