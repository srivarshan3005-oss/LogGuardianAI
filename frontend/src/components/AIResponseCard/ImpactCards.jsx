import { memo } from 'react'
import { Briefcase, Cpu, Wrench, Shield } from 'lucide-react'

export const BusinessImpactCard = memo(function BusinessImpactCard({ text }) {
  if (!text) return null
  return (
    <div>
      <p className="text-xs font-semibold text-rose-300 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
        <Briefcase size={13} /> Business impact
      </p>
      <p className="text-sm text-slate-300 leading-relaxed">{text}</p>
    </div>
  )
})

export const TechnicalImpactCard = memo(function TechnicalImpactCard({ text }) {
  if (!text) return null
  return (
    <div>
      <p className="text-xs font-semibold text-sky-300 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
        <Cpu size={13} /> Technical impact
      </p>
      <p className="text-sm text-slate-300 leading-relaxed">{text}</p>
    </div>
  )
})

export const RecommendedFixCard = memo(function RecommendedFixCard({ text }) {
  if (!text) return null
  return (
    <div>
      <p className="text-xs font-semibold text-emerald-400 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
        <Wrench size={13} /> Recommended fix
      </p>
      <p className="text-sm text-slate-300 leading-relaxed">{text}</p>
    </div>
  )
})

export const PreventionCard = memo(function PreventionCard({ text }) {
  if (!text) return null
  return (
    <div>
      <p className="text-xs font-semibold text-amber-400 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
        <Shield size={13} /> Prevention strategy
      </p>
      <p className="text-sm text-slate-300 leading-relaxed">{text}</p>
    </div>
  )
})
