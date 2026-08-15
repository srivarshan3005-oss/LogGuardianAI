import { memo } from 'react'

function colorFor(score) {
  if (score >= 80) return 'from-emerald-400 to-cyan-400'
  if (score >= 60) return 'from-amber-400 to-orange-400'
  return 'from-red-400 to-rose-500'
}

function ConfidenceMeter({ score }) {
  const value = Math.max(0, Math.min(100, score ?? 0))
  return (
    <div>
      <p className="text-xs text-slate-500 mb-1">AI confidence</p>
      <div className="flex items-center gap-2">
        <div className="flex-1 h-2 rounded-full bg-white/10 overflow-hidden">
          <div
            className={`h-full bg-gradient-to-r ${colorFor(value)} transition-all duration-500`}
            style={{ width: `${value}%` }}
          />
        </div>
        <span className="text-sm font-semibold text-slate-200">{value}%</span>
      </div>
    </div>
  )
}

export default memo(ConfidenceMeter)
