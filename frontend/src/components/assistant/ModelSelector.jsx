import { useTheme } from '../../hooks/useTheme'

/** Provider + model picker. `catalog` is the response of GET /ai/chat/models. Value: { provider: 'auto'|name, model, fallback }. */
export default function ModelSelector({ catalog, value, onChange }) {
  const { theme } = useTheme()
  const dark = theme === 'dark'
  const providers = catalog?.providers || []
  const current = providers.find((p) => p.name === value.provider)
  const field = `rounded-lg border bg-transparent px-2 py-1.5 text-xs outline-none focus:border-cyan-500/60 ${dark ? 'border-white/15' : 'border-slate-300'}`

  return (
    <div className="flex flex-wrap items-center gap-2">
      <label className="flex items-center gap-1.5 text-xs text-slate-500">
        <span>Provider</span>
        <select aria-label="Provider" value={value.provider} className={field}
          onChange={(e) => onChange({ provider: e.target.value, model: '', fallback: false })}>
          <option value="auto">Auto (first available)</option>
          {providers.map((p) => (
            <option key={p.name} value={p.name} disabled={!p.available}>
              {p.label}{p.kind === 'local' ? ' (local)' : ''}{p.available ? '' : ` — unavailable`}
            </option>
          ))}
        </select>
      </label>

      {value.provider !== 'auto' && current && (
        <>
          <label className="flex items-center gap-1.5 text-xs text-slate-500">
            <span>Model</span>
            <input aria-label="Model" list="chat-model-options" value={value.model} placeholder={current.default_model} maxLength={120}
              onChange={(e) => onChange({ ...value, model: e.target.value.trim() })} className={`${field} w-44`} />
            <datalist id="chat-model-options">
              {current.models.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
            </datalist>
          </label>
          <label className="flex items-center gap-1.5 text-xs text-slate-500">
            <input type="checkbox" checked={value.fallback} onChange={(e) => onChange({ ...value, fallback: e.target.checked })} />
            <span>Fall back if it fails</span>
          </label>
        </>
      )}
      {value.provider === 'auto' && catalog && (
        <span className="text-xs text-slate-500">
          Order: {catalog.auto_order.filter((n) => providers.find((p) => p.name === n)?.available).join(' → ') || 'none available'}
        </span>
      )}
    </div>
  )
}
