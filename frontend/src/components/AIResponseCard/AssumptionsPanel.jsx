import { memo } from 'react'
import { HelpCircle, AlertTriangle } from 'lucide-react'

export const AssumptionsPanel = memo(function AssumptionsPanel({ assumptions = [] }) {
  if (!assumptions.length) return null
  return (
    <div className="p-3 rounded-xl border border-amber-500/20 bg-amber-500/5">
      <p className="text-xs font-semibold text-amber-300 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
        <HelpCircle size={13} /> Assumptions
      </p>
      <ul className="space-y-1">
        {assumptions.map((a, i) => (
          <li key={i} className="text-xs text-slate-300 flex gap-1.5">
            <span className="text-amber-400">•</span> {a}
          </li>
        ))}
      </ul>
    </div>
  )
})

export const LimitationsPanel = memo(function LimitationsPanel({ limitations = [] }) {
  if (!limitations.length) return null
  return (
    <div className="p-3 rounded-xl border border-slate-500/20 bg-slate-500/5">
      <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
        <AlertTriangle size={13} /> Limitations
      </p>
      <ul className="space-y-1">
        {limitations.map((l, i) => (
          <li key={i} className="text-xs text-slate-400 flex gap-1.5">
            <span className="text-slate-500">•</span> {l}
          </li>
        ))}
      </ul>
    </div>
  )
})
