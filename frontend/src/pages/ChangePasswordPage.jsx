import { useState, useRef } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Loader2, KeyRound, ArrowLeft } from 'lucide-react'
import Card from '../components/Card'
import PasswordInput from '../components/PasswordInput'
import PasswordStrengthMeter from '../components/PasswordStrengthMeter'
import { getPasswordRequirementError } from '../utils/passwordStrength'
import { useToast } from '../hooks/useToast'
import * as authService from '../services/authService'

export default function ChangePasswordPage() {
  const toast = useToast()
  const navigate = useNavigate()
  const submittingRef = useRef(false)

  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [touched, setTouched] = useState({})
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  const newPasswordError = newPassword ? getPasswordRequirementError(newPassword) : null
  const confirmError = confirmPassword && confirmPassword !== newPassword ? "Passwords don't match." : null
  const sameAsCurrentError =
    newPassword && currentPassword && newPassword === currentPassword
      ? 'New password must be different from your current password.'
      : null

  const isValid =
    currentPassword.length > 0 &&
    !getPasswordRequirementError(newPassword) &&
    confirmPassword === newPassword &&
    !sameAsCurrentError

  const handleSubmit = async (e) => {
    e.preventDefault()
    setTouched({ currentPassword: true, newPassword: true, confirmPassword: true })
    setError(null)
    if (submittingRef.current || loading) return
    if (!isValid) return

    submittingRef.current = true
    setLoading(true)
    try {
      await authService.changePassword(currentPassword, newPassword)
      toast.success('Password changed successfully.')
      navigate('/settings', { replace: true })
    } catch (err) {
      setError(err.message || 'Could not change your password.')
    } finally {
      setLoading(false)
      submittingRef.current = false
    }
  }

  return (
    <div className="max-w-md slide-in">
      <Link to="/settings" className="inline-flex items-center gap-1.5 text-xs text-slate-500 hover:text-slate-300 mb-4">
        <ArrowLeft size={13} /> Back to settings
      </Link>

      <Card className="p-8">
        <h1 className="text-lg font-bold text-white mb-1">Change password</h1>
        <p className="text-sm text-slate-500 mb-6">
          Enter your current password, then choose a new one.
        </p>

        <form onSubmit={handleSubmit} className="space-y-4" noValidate>
          <div>
            <label htmlFor="cp-current" className="text-xs text-slate-400 mb-1.5 block">
              Current password
            </label>
            <PasswordInput
              id="cp-current"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              onBlur={() => setTouched((t) => ({ ...t, currentPassword: true }))}
              autoComplete="current-password"
              required
            />
          </div>

          <div>
            <label htmlFor="cp-new" className="text-xs text-slate-400 mb-1.5 block">
              New password
            </label>
            <PasswordInput
              id="cp-new"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              onBlur={() => setTouched((t) => ({ ...t, newPassword: true }))}
              autoComplete="new-password"
              required
              hasError={Boolean(touched.newPassword && (newPasswordError || sameAsCurrentError))}
              aria-invalid={Boolean(touched.newPassword && (newPasswordError || sameAsCurrentError))}
              aria-describedby="cp-new-error"
            />
            <PasswordStrengthMeter password={newPassword} />
            {touched.newPassword && (newPasswordError || sameAsCurrentError) && (
              <p id="cp-new-error" className="text-[11px] text-red-400 mt-1">
                {newPasswordError || sameAsCurrentError}
              </p>
            )}
          </div>

          <div>
            <label htmlFor="cp-confirm" className="text-xs text-slate-400 mb-1.5 block">
              Confirm new password
            </label>
            <PasswordInput
              id="cp-confirm"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              onBlur={() => setTouched((t) => ({ ...t, confirmPassword: true }))}
              autoComplete="new-password"
              required
              hasError={Boolean(touched.confirmPassword && confirmError)}
              aria-invalid={Boolean(touched.confirmPassword && confirmError)}
              aria-describedby="cp-confirm-error"
            />
            {touched.confirmPassword && confirmError && (
              <p id="cp-confirm-error" className="text-[11px] text-red-400 mt-1">{confirmError}</p>
            )}
          </div>

          {error && (
            <p role="alert" className="text-xs text-red-400 bg-red-500/10 border border-red-500/20 rounded-lg px-3 py-2">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-r from-cyan-500 to-indigo-600 text-white text-sm font-semibold disabled:opacity-60 transition-opacity"
          >
            {loading ? <Loader2 size={15} className="animate-spin" /> : <KeyRound size={15} />}
            {loading ? 'Changing password...' : 'Change password'}
          </button>
        </form>
      </Card>
    </div>
  )
}
