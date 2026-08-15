import { memo } from 'react'
import { GitBranch, AlertCircle, BookOpen } from 'lucide-react'

export const AlternativeFixes = memo(function AlternativeFixes({ fixes = [] }) {
  if (!fixes.length) return null
  return (
    <div>
      <p className="text-xs font-semibold text-emerald-300 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
        <GitBranch size={13} /> Alternative fixes
      </p>
      <ul className="space-y-1.5">
        {fixes.map((f, i) => (
          <li key={i} className="text-sm text-slate-300 flex gap-2">
            <span className="text-emerald-400 font-mono text-xs mt-0.5">{i + 1}.</span> {f}
          </li>
        ))}
      </ul>
    </div>
  )
})

export const RelatedIncidents = memo(function RelatedIncidents({ ids = [] }) {
  if (!ids.length) return null
  return (
    <div>
      <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
        <AlertCircle size={13} /> Related incidents
      </p>
      <div className="flex flex-wrap gap-1.5">
        {ids.map((id) => (
          <span key={id} className="text-[11px] font-mono px-2 py-0.5 rounded-full border border-white/10 text-slate-300 bg-white/5">{id}</span>
        ))}
      </div>
    </div>
  )
})

export const RelatedDocumentation = memo(function RelatedDocumentation({ docs = [] }) {
  if (!docs.length) return null
  return (
    <div>
      <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
        <BookOpen size={13} /> Related documentation
      </p>
      <div className="flex flex-wrap gap-1.5">
        {docs.map((d, i) => (
          <span key={i} className="text-[11px] px-2 py-0.5 rounded-full border border-white/10 text-slate-300 bg-white/5">{d}</span>
        ))}
      </div>
    </div>
  )
})
