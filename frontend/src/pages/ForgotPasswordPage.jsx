import { useState, useRef } from 'react'
import { Link } from 'react-router-dom'
import { Loader2, Mail, CheckCircle2 } from 'lucide-react'
import Card from '../components/Card'
import { EMAIL_RE } from '../utils/validators'
import * as authService from '../services/authService'

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState('')
  const [touched, setTouched] = useState(false)
  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState(null) // { detail, dev_reset_token?, dev_note? }
  const [error, setError] = useState(null)
  const submittingRef = useRef(false)

  const emailError = touched && email && !EMAIL_RE.test(email) ? 'Enter a valid email address.' : null
  const isValid = EMAIL_RE.test(email)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setTouched(true)
    setError(null)
    if (submittingRef.current || loading || !isValid) return

    submittingRef.current = true
    setLoading(true)
    try {
      const data = await authService.forgotPassword(email)
      setResult(data)
    } catch (err) {
      setError(err.message || 'Something went wrong. Please try again.')
    } finally {
      setLoading(false)
      submittingRef.current = false
    }
  }

  if (result) {
    return (
      <Card className="p-8 slide-in">
        <div className="w-11 h-11 rounded-xl bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center mb-4">
          <CheckCircle2 size={20} className="text-emerald-400" />
        </div>
        <h1 className="text-lg font-bold text-white mb-1">Check your email</h1>
        <p className="text-sm text-slate-400 mb-4">{result.detail}</p>

        {result.dev_reset_token && (
          <div className="rounded-xl border border-amber-500/20 bg-amber-500/5 p-4 space-y-2">
            <p className="text-[11px] text-amber-300 font-semibold uppercase tracking-wide">
              Development mode — no email server configured
            </p>
            <p className="text-xs text-slate-400">{result.dev_note}</p>
            <Link
              to={`/reset-password?token=${encodeURIComponent(result.dev_reset_token)}`}
              className="inline-block text-xs font-medium text-cyan-400 hover:text-cyan-300 break-all"
            >
              Continue to reset password →
            </Link>
          </div>
        )}

        <p className="text-xs text-slate-500 text-center pt-5">
          <Link to="/login" className="text-cyan-400 hover:text-cyan-300 font-medium">
            Back to sign in
          </Link>
        </p>
      </Card>
    )
  }

  return (
    <Card className="p-8 slide-in">
      <h1 className="text-lg font-bold text-white mb-1">Forgot your password?</h1>
      <p className="text-sm text-slate-500 mb-6">
        Enter the email on your account and we'll send you reset instructions.
      </p>

      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        <div>
          <label htmlFor="fp-email" className="text-xs text-slate-400 mb-1.5 block">
            Email
          </label>
          <input
            id="fp-email"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            onBlur={() => setTouched(true)}
            autoComplete="email"
            autoFocus
            required
            aria-invalid={Boolean(emailError)}
            aria-describedby="fp-email-error"
            className={`w-full bg-white/5 border rounded-lg px-3 py-2.5 text-sm text-slate-200 focus:outline-none focus:ring-2 ${
              emailError ? 'border-red-500/50 focus:ring-red-500/40' : 'border-white/10 focus:ring-cyan-500/40'
            }`}
          />
          {emailError && <p id="fp-email-error" className="text-[11px] text-red-400 mt-1">{emailError}</p>}
        </div>

        {error && (
          <p role="alert" className="text-xs text-red-400 bg-red-500/10 border border-red-500/20 rounded-lg px-3 py-2">
            {error}
          </p>
        )}

        <button
          type="submit"
          disabled={loading}
          className="w-full flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-r from-cyan-700 to-indigo-700 text-white text-sm font-semibold disabled:opacity-60 transition-opacity"
        >
          {loading ? <Loader2 size={15} className="animate-spin" /> : <Mail size={15} />}
          {loading ? 'Sending...' : 'Send reset instructions'}
        </button>

        <p className="text-xs text-slate-500 text-center pt-1">
          <Link to="/login" className="text-cyan-400 hover:text-cyan-300 font-medium">
            Back to sign in
          </Link>
        </p>
      </form>
    </Card>
  )
}
