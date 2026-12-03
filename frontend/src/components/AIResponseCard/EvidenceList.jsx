import { memo } from 'react'
import { FileText, AlertCircle, BookOpen, History, MessageSquare, HelpCircle } from 'lucide-react'

const ICONS = {
  log: FileText,
  incident: AlertCircle,
  knowledge_base: BookOpen,
  prior_analysis: History,
  user_input: MessageSquare,
  other: HelpCircle,
}

function EvidenceList({ evidence = [] }) {
  if (!evidence.length) return null
  return (
    <div>
      <p className="text-xs font-semibold text-cyan-300 uppercase tracking-wide mb-1.5">Evidence</p>
      <div className="space-y-1.5">
        {evidence.map((e, i) => {
          const Icon = ICONS[e.kind] || ICONS.other
          return (
            <div key={i} className="flex gap-2 p-2.5 rounded-lg border border-white/10 bg-white/[0.02]">
              <Icon size={14} className="text-cyan-400 mt-0.5 shrink-0" />
              <div className="min-w-0">
                <p className="text-[11px] font-mono text-slate-500">{e.kind}{e.reference ? ` · ${e.reference}` : ''}</p>
                {e.excerpt && <p className="text-xs text-slate-300 truncate">{e.excerpt}</p>}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export default memo(EvidenceList)
