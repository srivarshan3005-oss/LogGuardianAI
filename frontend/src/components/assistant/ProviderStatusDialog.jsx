import { useEffect, useRef, useState } from 'react'
import { Activity, CheckCircle2, Loader2, XCircle, X } from 'lucide-react'
import { getProviderHealth, testProvider } from '../../services/chatService'
import { useTheme } from '../../hooks/useTheme'

// What each provider costs / needs. Mirrors docs/AI_PROVIDERS.md.
const COST_NOTE = {
  ollama: 'Free & open source. Runs on your own hardware (needs enough RAM/VRAM for the model).',
  claude: 'Needs an Anthropic API key. Paid per use after any credits.',
  openai: 'Needs an OpenAI API key. Paid per use.',
  gemini: 'Needs a Google API key. A free tier exists but has quotas and rate limits.',
  openai_compatible: 'Depends on the endpoint you configured (e.g. a local server is free; hosted services may have free tiers with quotas).',
}

export default function ProviderStatusDialog({ open, catalog, onClose }) {
  const { theme } = useTheme()
  const dark = theme === 'dark'
  const [health, setHealth] = useState(null)
  const [healthLoading, setHealthLoading] = useState(false)
  const [healthError, setHealthError] = useState(null)
  const [tests, setTests] = useState({})
  const closeRef = useRef(null)
  const returnFocus = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    returnFocus.current = document.activeElement
    closeRef.current?.focus()
    return () => returnFocus.current?.focus?.()
  }, [open])

  if (!open) return null

  async function checkHealth() {
    setHealthLoading(true)
    setHealthError(null)
    try {
      const res = await getProviderHealth()
      setHealth(Object.fromEntries(res.providers.map((p) => [p.name, p])))
    } catch (err) {
      setHealthError(err?.message || 'Health check failed.')
    } finally {
      setHealthLoading(false)
    }
  }

  async function runTest(name) {
    setTests((t) => ({ ...t, [name]: { running: true } }))
    try {
      const result = await testProvider(name)
      setTests((t) => ({ ...t, [name]: { running: false, result } }))
    } catch (err) {
      setTests((t) => ({ ...t, [name]: { running: false, result: { ok: false, error: err?.message || 'Test failed.' } } }))
    }
  }

  const providers = catalog?.providers || []
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onKeyDown={(e) => e.key === 'Escape' && onClose()}>
      <div className="absolute inset-0 bg-black/60" onClick={onClose} aria-hidden="true" />
      <div role="dialog" aria-modal="true" aria-labelledby="providers-title"
        className={`relative max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-2xl border p-5 shadow-2xl ${dark ? 'border-white/10 bg-[#111a2e] text-slate-100' : 'border-slate-200 bg-white text-slate-900'}`}>
        <div className="flex items-center justify-between">
          <h2 id="providers-title" className="text-lg font-semibold">AI providers</h2>
          <button ref={closeRef} type="button" onClick={onClose} aria-label="Close provider status" className="rounded-lg p-1.5 hover:bg-slate-500/20"><X size={18} aria-hidden="true" /></button>
        </div>
        <p className="mt-1 text-sm text-slate-500">Keys are configured on the server (or in Settings for your personal key) and are never shown here.</p>
        <button type="button" onClick={checkHealth} disabled={healthLoading}
          className="mt-3 inline-flex items-center gap-2 rounded-lg bg-cyan-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-cyan-800 disabled:opacity-50">
          {healthLoading ? <Loader2 size={14} className="animate-spin" aria-hidden="true" /> : <Activity size={14} aria-hidden="true" />} Check all providers
        </button>
        {healthError && <p role="alert" className="mt-2 text-sm text-red-400">{healthError}</p>}

        <ul className="mt-4 space-y-3">
          {providers.map((p) => {
            const h = health?.[p.name]
            const t = tests[p.name]
            return (
              <li key={p.name} className={`rounded-xl border p-3 ${dark ? 'border-white/10' : 'border-slate-200'}`}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="font-medium">{p.label}</span>
                    <span className={`ml-2 rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${p.kind === 'local' ? 'bg-emerald-500/20 text-emerald-400' : 'bg-slate-500/20 text-slate-400'}`}>{p.kind}</span>
                  </div>
                  <button type="button" onClick={() => runTest(p.name)} disabled={!p.available || t?.running} aria-label={`Test ${p.label}`}
                    className="rounded-lg border border-white/15 px-2.5 py-1 text-xs hover:bg-slate-500/15 disabled:cursor-not-allowed disabled:opacity-40">
                    {t?.running ? 'Testing…' : 'Send test message'}
                  </button>
                </div>
                <p className="mt-1 text-xs text-slate-500">{COST_NOTE[p.name]}</p>
                <p className="mt-1 text-xs">
                  {p.available ? <span className="text-emerald-400">Configured and permitted{p.uses_personal_key ? ' (using your personal key)' : ''}</span>
                    : <span className="text-amber-400">Unavailable{p.reason ? `: ${p.reason}` : ''}</span>}
                  {' · default model: '}<code>{p.default_model || '—'}</code>
                </p>
                {h && h.reachable != null && (
                  <p className="mt-1 flex items-center gap-1 text-xs" role="status">
                    {h.reachable ? <CheckCircle2 size={13} className="text-emerald-400" aria-hidden="true" /> : <XCircle size={13} className="text-red-400" aria-hidden="true" />}
                    {h.detail}
                  </p>
                )}
                {t?.result && (
                  <p className="mt-1 flex items-start gap-1 text-xs" role="status">
                    {t.result.ok ? <CheckCircle2 size={13} className="mt-0.5 shrink-0 text-emerald-400" aria-hidden="true" /> : <XCircle size={13} className="mt-0.5 shrink-0 text-red-400" aria-hidden="true" />}
                    <span>{t.result.ok ? `Replied “${t.result.reply_preview}” in ${t.result.latency_ms} ms (model ${t.result.model})` : t.result.error}</span>
                  </p>
                )}
              </li>
            )
          })}
        </ul>
      </div>
    </div>
  )
}
