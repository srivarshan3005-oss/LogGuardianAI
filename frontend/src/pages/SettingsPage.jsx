import { useState, useEffect, useCallback } from 'react'
import { Moon, Sun, UserCog, KeyRound, Loader2, CheckCircle2, Circle, Trash2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import Card from '../components/Card'
import Avatar from '../components/Avatar'
import { useTheme } from '../hooks/useTheme'
import { usePreferences } from '../hooks/usePreferences'
import { useAuth } from '../hooks/useAuth'
import { useToast } from '../hooks/useToast'
import * as userAiSettingsService from '../services/userAiSettingsService'
import apiClient from '../api/apiClient'
import MemorySettings from '../components/settings/MemorySettings'

const AI_KEY_PROVIDERS = [
  { value: 'claude', label: 'Claude (Anthropic)' },
  { value: 'openai', label: 'OpenAI' },
  { value: 'gemini', label: 'Gemini (Google)' },
]

// Personal "Bring Your Own AI API Key" — lets this one user's AI requests
// use their own provider key instead of the server-managed key, without
// affecting any other user. See backend app/routers/user_ai_settings.py.
function PersonalAiKeySettings() {
  const toast = useToast()
  const [status, setStatus] = useState(null) // { configured, provider, masked_key } from the backend, never the real key
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [provider, setProvider] = useState('claude')
  const [apiKey, setApiKey] = useState('')
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [saveError, setSaveError] = useState(null)

  const load = useCallback(() => {
    setLoading(true)
    setLoadError(null)
    userAiSettingsService
      .getAiSettings()
      .then((data) => {
        setStatus(data)
        if (data.provider) setProvider(data.provider)
      })
      .catch((err) => setLoadError(err.message || 'Could not load your AI key settings.'))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const handleSave = async (e) => {
    e.preventDefault()
    if (!apiKey.trim() || saving) return
    setSaving(true)
    setSaveError(null)
    try {
      const data = await userAiSettingsService.saveAiSettings(provider, apiKey.trim())
      setStatus(data)
      setApiKey('') // clear the input — the raw key is never kept in state after a successful save
      toast.success('Personal API key saved.')
    } catch (err) {
      setSaveError(err.message || 'Could not save your API key.')
    } finally {
      setSaving(false)
    }
  }

  const handleDelete = async () => {
    if (deleting) return
    setDeleting(true)
    try {
      await userAiSettingsService.deleteAiSettings()
      setStatus({ configured: false, provider: null, masked_key: null })
      toast.success('Personal API key removed.')
    } catch (err) {
      toast.error(err.message || 'Could not remove your API key.')
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div>
      <p className="text-xs text-slate-400 mb-1.5">Personal API key (optional)</p>

      {loading ? (
        <p className="text-xs text-slate-500 flex items-center gap-1.5">
          <Loader2 size={12} className="animate-spin" /> Loading...
        </p>
      ) : loadError ? (
        <p role="alert" className="text-xs text-red-400 bg-red-500/10 border border-red-500/20 rounded-lg px-3 py-2">
          {loadError}
        </p>
      ) : (
        <>
          <p className="text-xs mb-3">
            {status?.configured ? (
              <span className="text-emerald-400 flex items-center gap-1.5">
                <CheckCircle2 size={13} /> API key configured ({status.provider}) · <code className="mono">{status.masked_key}</code>
              </span>
            ) : (
              <span className="text-slate-500 flex items-center gap-1.5">
                <Circle size={13} /> No personal API key configured
              </span>
            )}
          </p>

          <form onSubmit={handleSave} className="space-y-2" noValidate>
            <select
              aria-label="AI provider"
              value={provider}
              onChange={(e) => setProvider(e.target.value)}
              className="w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200"
            >
              {AI_KEY_PROVIDERS.map((p) => (
                <option key={p.value} value={p.value}>{p.label}</option>
              ))}
            </select>
            <input
              type="password"
              aria-label="Personal API key"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder="sk-ant-..."
              autoComplete="off"
              className="w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200 placeholder:text-slate-600"
            />
            {saveError && (
              <p role="alert" className="text-[11px] text-red-400 bg-red-500/10 border border-red-500/20 rounded-lg px-3 py-2">
                {saveError}
              </p>
            )}
            <div className="flex gap-2">
              <button
                type="submit"
                disabled={saving || !apiKey.trim()}
                className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-gradient-to-r from-cyan-700 to-indigo-700 text-white text-sm font-semibold disabled:opacity-60 transition-opacity"
              >
                {saving ? <Loader2 size={14} className="animate-spin" /> : null}
                {saving ? 'Saving...' : status?.configured ? 'Update key' : 'Save key'}
              </button>
              {status?.configured && (
                <button
                  type="button"
                  onClick={handleDelete}
                  disabled={deleting}
                  className="flex items-center gap-1.5 px-3 py-2 rounded-xl border border-white/10 text-xs text-slate-300 hover:bg-white/5 disabled:opacity-60"
                >
                  <Trash2 size={13} /> {deleting ? 'Removing...' : 'Remove key'}
                </button>
              )}
            </div>
          </form>
          <p className="text-[11px] text-slate-500 mt-2">
            The backend already holds a managed <code className="mono">ANTHROPIC_API_KEY</code> shared by everyone.
            Saving your own key here makes only your AI requests use it instead — it's stored encrypted, never
            shown again in full, and never affects other users.
          </p>
        </>
      )}
    </div>
  )
}

export default function SettingsPage() {
  const { theme, setTheme } = useTheme()
  const {
    notificationsEnabled, setNotificationsEnabled,
    aiModel, setAiModel,
    language, setLanguage,
  } = usePreferences()
  const { user } = useAuth()
  const toast = useToast()

  useEffect(() => {
    let active = true
    apiClient.get('/settings/preferences').then(({ data }) => {
      if (active && ['dark', 'light'].includes(data.settings?.theme)) setTheme(data.settings.theme)
    }).catch(() => { if (active) toast.error('Could not load saved preferences.') })
    return () => { active = false }
  }, [setTheme, toast])

  const saveTheme = async (value) => {
    setTheme(value)
    try { await apiClient.patch('/settings/preferences', { settings: { theme: value } }) }
    catch (error) { toast.error(error.response?.data?.detail || 'Could not save appearance preference.') }
  }

  return (
    <div className="max-w-2xl space-y-6 slide-in">
      <Card className="p-6">
        <h2 className="text-sm font-semibold text-slate-200 mb-4">Profile</h2>
        <div className="flex items-center gap-4">
          <Avatar user={user} size="md" />
          <div className="flex-1 min-w-0">
            <p className="text-sm font-semibold text-slate-200 truncate">
              {user?.display_name || user?.username || '...'}
            </p>
            <p className="text-xs text-slate-500 truncate">{user?.email}</p>
            <p className="text-[11px] text-slate-600 mt-0.5 capitalize">@{user?.username} · {user?.role}</p>
          </div>
          <div className="flex flex-col sm:flex-row gap-2 shrink-0">
            <Link
              to="/edit-profile"
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-white/10 text-xs text-slate-300 hover:bg-white/5"
            >
              <UserCog size={13} /> Edit profile
            </Link>
            <Link
              to="/change-password"
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-white/10 text-xs text-slate-300 hover:bg-white/5"
            >
              <KeyRound size={13} /> Change password
            </Link>
          </div>
        </div>
      </Card>

      <MemorySettings />

      <Card className="p-6">
        <h2 className="text-sm font-semibold text-slate-200 mb-4">Appearance</h2>
        <div className="flex items-center justify-between">
          <p className="text-sm text-slate-400">Theme</p>
          <div className="flex gap-2">
            <button onClick={() => saveTheme('dark')} className={`px-3 py-1.5 rounded-lg text-xs flex items-center gap-1.5 border ${theme === 'dark' ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 text-slate-400'}`}>
              <Moon size={13} /> Dark
            </button>
            <button onClick={() => saveTheme('light')} className={`px-3 py-1.5 rounded-lg text-xs flex items-center gap-1.5 border ${theme === 'light' ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 text-slate-400'}`}>
              <Sun size={13} /> Light
            </button>
          </div>
        </div>
        <p className="text-[11px] text-slate-500 mt-2">Theme applies instantly across the entire platform, including charts, cards, and navigation.</p>
      </Card>

      <Card className="p-6">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-200">Notifications</h2>
            <p className="text-[11px] text-slate-500 mt-1">Poll the backend for new critical and fatal incidents and show them in the notification bell.</p>
          </div>
          <button
            onClick={() => setNotificationsEnabled((v) => !v)}
            role="switch"
            aria-checked={Boolean(notificationsEnabled)}
            aria-label="Toggle real-time notifications"
            className={`w-11 h-6 rounded-full relative transition-colors shrink-0 ${notificationsEnabled ? 'bg-cyan-500' : 'bg-white/15'}`}
          >
            <span className={`absolute top-0.5 w-5 h-5 rounded-full bg-white transition-transform ${notificationsEnabled ? 'translate-x-5' : 'translate-x-0.5'}`} />
          </button>
        </div>
      </Card>

      <Card className="p-6 space-y-4">
        <h2 className="text-sm font-semibold text-slate-200">AI configuration</h2>
        <div>
          <label htmlFor="settings-ai-model" className="block text-xs text-slate-400 mb-1.5">Model</label>
          <select id="settings-ai-model" value={aiModel} onChange={(e) => setAiModel(e.target.value)} className="w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200">
            <option>claude-sonnet-5 (recommended)</option>
            <option>claude-opus-4-8</option>
            <option>claude-haiku-4-5</option>
          </select>
          <p className="text-[11px] text-slate-500 mt-1">The model actually used is configured server-side via the backend's <code className="mono">ANTHROPIC_MODEL</code> env var — this selector is a client preference hint.</p>
        </div>
        <div>
          <label htmlFor="settings-language" className="block text-xs text-slate-400 mb-1.5">Language</label>
          <select id="settings-language" value={language} onChange={(e) => setLanguage(e.target.value)} className="w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200">
            <option>English</option>
            <option>Hindi</option>
            <option>Tamil</option>
            <option>Spanish</option>
          </select>
        </div>
        <PersonalAiKeySettings />
      </Card>
    </div>
  )
}
