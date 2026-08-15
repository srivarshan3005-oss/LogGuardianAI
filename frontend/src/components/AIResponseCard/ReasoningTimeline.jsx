import { memo } from 'react'
import { Brain } from 'lucide-react'

function ReasoningTimeline({ reasoningSummary, whatHappened, whyItHappened }) {
  if (!reasoningSummary && !whatHappened && !whyItHappened) return null

  const steps = [
    whatHappened && { label: 'What happened', text: whatHappened },
    whyItHappened && { label: 'Why it happened', text: whyItHappened },
    reasoningSummary && { label: 'How this conclusion was reached', text: reasoningSummary },
  ].filter(Boolean)

  return (
    <div>
      <p className="text-xs font-semibold text-indigo-300 uppercase tracking-wide mb-2 flex items-center gap-1.5">
        <Brain size={13} /> Reasoning
      </p>
      <ol className="relative border-l border-white/10 pl-4 space-y-3">
        {steps.map((s, i) => (
          <li key={i} className="relative">
            <span className="absolute -left-[21px] top-1 w-2.5 h-2.5 rounded-full bg-indigo-400" />
            <p className="text-[11px] font-semibold text-slate-400 uppercase tracking-wide">{s.label}</p>
            <p className="text-sm text-slate-300 leading-relaxed">{s.text}</p>
          </li>
        ))}
      </ol>
    </div>
  )
}

export default memo(ReasoningTimeline)
