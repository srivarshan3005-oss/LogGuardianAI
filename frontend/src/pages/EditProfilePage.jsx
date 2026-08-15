import { useState, useRef } from 'react'
import { Link } from 'react-router-dom'
import { Loader2, Save, Camera, KeyRound } from 'lucide-react'
import Card from '../components/Card'
import Avatar from '../components/Avatar'
import { useAuth } from '../hooks/useAuth'
import { useToast } from '../hooks/useToast'
import * as authService from '../services/authService'
import { EMAIL_RE } from '../utils/validators'

const MAX_AVATAR_BYTES = 2 * 1024 * 1024

export default function EditProfilePage() {
  const { user, refreshProfile } = useAuth()
  const toast = useToast()
  const fileInputRef = useRef(null)
  const submittingRef = useRef(false)

  const [displayName, setDisplayName] = useState(user?.display_name || '')
  const [email, setEmail] = useState(user?.email || '')
  const [saving, setSaving] = useState(false)
  const [uploadingAvatar, setUploadingAvatar] = useState(false)
  const [emailError, setEmailError] = useState(null)

  if (!user) {
    return (
      <div className="max-w-2xl flex items-center justify-center py-16 text-slate-500 text-sm gap-2">
        <Loader2 size={16} className="animate-spin" /> Loading your profile...
      </div>
    )
  }

  const handleSave = async (e) => {
    e.preventDefault()
    setEmailError(null)

    if (!EMAIL_RE.test(email)) {
      setEmailError('Enter a valid email address.')
      return
    }
    if (submittingRef.current || saving) return

    submittingRef.current = true
    setSaving(true)
    try {
      await authService.updateProfile({ displayName, email })
      await refreshProfile()
      toast.success('Profile updated.')
    } catch (err) {
      toast.error(err.message || 'Could not update your profile.')
    } finally {
      setSaving(false)
      submittingRef.current = false
    }
  }

  const handleAvatarPick = () => fileInputRef.current?.click()

  const handleAvatarChange = async (e) => {
    const file = e.target.files?.[0]
    e.target.value = '' // allow re-selecting the same file later
    if (!file) return

    if (!file.type.startsWith('image/')) {
      toast.error('Please choose an image file.')
      return
    }
    if (file.size > MAX_AVATAR_BYTES) {
      toast.error('Avatar image must be under 2MB.')
      return
    }
    if (uploadingAvatar) return

    setUploadingAvatar(true)
    try {
      const dataUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(reader.result)
        reader.onerror = () => reject(new Error('Could not read that file.'))
        reader.readAsDataURL(file)
      })
      await authService.uploadAvatar(dataUrl)
      await refreshProfile()
      toast.success('Avatar updated.')
    } catch (err) {
      toast.error(err.message || 'Could not upload your avatar.')
    } finally {
      setUploadingAvatar(false)
    }
  }

  return (
    <div className="max-w-2xl space-y-6 slide-in">
      <Card className="p-6 space-y-5">
        <h1 className="text-sm font-semibold text-slate-200">Edit profile</h1>

        <div className="flex items-center gap-4">
          <div className="relative">
            <Avatar user={user} size="lg" />
            <button
              type="button"
              onClick={handleAvatarPick}
              disabled={uploadingAvatar}
              aria-label="Change avatar"
              title="Change avatar"
              className="absolute -bottom-1 -right-1 w-7 h-7 rounded-full bg-cyan-500 hover:bg-cyan-400 flex items-center justify-center text-white disabled:opacity-60"
            >
              {uploadingAvatar ? <Loader2 size={13} className="animate-spin" /> : <Camera size={13} />}
            </button>
            <input
              ref={fileInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp,image/gif"
              onChange={handleAvatarChange}
              className="hidden"
              aria-hidden="true"
            />
          </div>
          <div className="min-w-0">
            <p className="text-sm font-semibold text-slate-200 truncate">{user.display_name || user.username}</p>
            <p className="text-xs text-slate-500 truncate">@{user.username} · {user.role}</p>
            <p className="text-[11px] text-slate-600 mt-1">JPG, PNG, WEBP or GIF, up to 2MB.</p>
          </div>
        </div>

        <form onSubmit={handleSave} className="space-y-4" noValidate>
          <div>
            <label htmlFor="ep-username" className="text-xs text-slate-400 mb-1.5 block">
              Username
            </label>
            <input
              id="ep-username"
              value={user.username}
              disabled
              aria-readonly="true"
              className="w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-500 cursor-not-allowed"
            />
            <p className="text-[11px] text-slate-600 mt-1">Usernames can't be changed.</p>
          </div>

          <div>
            <label htmlFor="ep-name" className="text-xs text-slate-400 mb-1.5 block">
              Display name
            </label>
            <input
              id="ep-name"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              maxLength={64}
              className="w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200 focus:outline-none focus:ring-2 focus:ring-cyan-500/40"
            />
          </div>

          <div>
            <label htmlFor="ep-email" className="text-xs text-slate-400 mb-1.5 block">
              Email
            </label>
            <input
              id="ep-email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              aria-invalid={Boolean(emailError)}
              aria-describedby="ep-email-error"
              className={`w-full bg-white/5 border rounded-lg px-3 py-2 text-sm text-slate-200 focus:outline-none focus:ring-2 ${
                emailError ? 'border-red-500/50 focus:ring-red-500/40' : 'border-white/10 focus:ring-cyan-500/40'
              }`}
            />
            {emailError && <p id="ep-email-error" className="text-[11px] text-red-400 mt-1">{emailError}</p>}
          </div>

          <div className="flex items-center gap-3 pt-1">
            <button
              type="submit"
              disabled={saving}
              className="flex items-center gap-2 px-4 py-2 rounded-xl bg-gradient-to-r from-cyan-500 to-indigo-600 text-white text-sm font-semibold disabled:opacity-60 transition-opacity"
            >
              {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
              {saving ? 'Saving...' : 'Save changes'}
            </button>
            <Link
              to="/change-password"
              className="flex items-center gap-2 px-4 py-2 rounded-xl border border-white/10 text-slate-300 text-sm font-medium hover:bg-white/5"
            >
              <KeyRound size={14} /> Change password
            </Link>
          </div>
        </form>
      </Card>
    </div>
  )
}
