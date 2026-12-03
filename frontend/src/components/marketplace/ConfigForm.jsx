import { useState } from 'react'
import { btnPrimary, inputCls } from './shared'

// Renders the plugin's config_schema (restricted JSON-Schema subset: scalar and array-of-scalar properties).
// Validation of record is server-side; this form only builds correctly-typed values and blocks obviously empty required fields.
// `secret: true` properties are NEVER rendered as inputs: the runtime has no encrypted secret storage and rejects them.

function initial(schema, config) {
  const out = {}
  for (const [k, p] of Object.entries(schema?.properties || {})) {
    const v = config?.[k]
    if (p.type === 'array') out[k] = Array.isArray(v) ? v.join(', ') : ''
    else if (p.type === 'boolean') out[k] = v === undefined ? (p.default ?? false) : !!v
    else out[k] = v === undefined ? (p.default ?? '') : String(v)
  }
  return out
}

function convert(p, raw) {
  const cast = (t, s) => (t === 'integer' ? parseInt(s, 10) : t === 'number' ? parseFloat(s) : t === 'boolean' ? s === 'true' : s)
  if (p.type === 'array') return String(raw).split(',').map((s) => s.trim()).filter(Boolean).map((s) => cast(p.items?.type, s))
  if (p.type === 'boolean') return !!raw
  if (p.type === 'integer' || p.type === 'number') return cast(p.type, raw)
  return raw
}

export default function ConfigForm({ schema, config, disabled, busy, onSave, submitLabel = 'Save configuration', busyLabel = 'Saving…' }) {
  const props = Object.entries(schema?.properties || {})
  const required = new Set(schema?.required || [])
  const [values, setValues] = useState(() => initial(schema, config))
  const [localError, setLocalError] = useState('')

  if (!schema) return <p className="text-sm text-slate-500">This plugin declares no configuration.</p>

  function submit(e) {
    e.preventDefault()
    const out = {}
    for (const [k, p] of props) {
      if (p.secret) continue
      const raw = values[k]
      const empty = raw === '' || raw === undefined
      if (empty && p.type !== 'boolean') {
        if (required.has(k)) { setLocalError(`${p.title || k} is required.`); return }
        continue
      }
      const v = convert(p, raw)
      if ((p.type === 'integer' || p.type === 'number') && Number.isNaN(v)) { setLocalError(`${p.title || k} must be a number.`); return }
      out[k] = v
    }
    setLocalError('')
    onSave(out)
  }

  return (
    <form onSubmit={submit} className="space-y-4" aria-label="Plugin configuration">
      {props.map(([k, p]) => {
        const id = `cfg-${k}`
        const label = `${p.title || k}${required.has(k) ? ' *' : ''}`
        if (p.secret) {
          return (
            <div key={k}>
              <span className="block text-sm font-medium text-slate-300">{label}</span>
              <p className="text-xs text-amber-300">Secret values are not supported by this runtime (no encrypted secret storage). This setting cannot be configured.</p>
            </div>
          )
        }
        return (
          <div key={k}>
            {p.type === 'boolean' ? (
              <label htmlFor={id} className="flex items-center gap-2 text-sm text-slate-200">
                <input id={id} type="checkbox" disabled={disabled} checked={!!values[k]} onChange={(e) => setValues({ ...values, [k]: e.target.checked })} />{label}
              </label>
            ) : (
              <>
                <label htmlFor={id} className="mb-1 block text-sm font-medium text-slate-300">{label}</label>
                {p.enum ? (
                  <select id={id} disabled={disabled} className={inputCls} value={values[k]} onChange={(e) => setValues({ ...values, [k]: e.target.value })}>
                    <option value="">{required.has(k) ? 'Select…' : '(unset)'}</option>
                    {p.enum.map((o) => <option key={String(o)} value={String(o)}>{String(o)}</option>)}
                  </select>
                ) : (
                  <input id={id} disabled={disabled} className={inputCls}
                    type={p.type === 'integer' || p.type === 'number' ? 'number' : 'text'}
                    step={p.type === 'number' ? 'any' : undefined} min={p.minimum} max={p.maximum} maxLength={p.maxLength}
                    value={values[k]} onChange={(e) => setValues({ ...values, [k]: e.target.value })} />
                )}
              </>
            )}
            {p.type === 'array' && <p className="mt-1 text-xs text-slate-500">Comma-separated {p.items?.type || 'string'} values.</p>}
            {p.description && <p className="mt-1 text-xs text-slate-500">{p.description}</p>}
          </div>
        )
      })}
      {localError && <p role="alert" className="text-sm text-red-300">{localError}</p>}
      <button type="submit" className={btnPrimary} disabled={disabled || busy}>{busy ? busyLabel : submitLabel}</button>
    </form>
  )
}
