import { memo, useState } from 'react'
import { ChevronDown, ChevronUp } from 'lucide-react'
import ConfidenceMeter from './ConfidenceMeter'
import EvidenceList from './EvidenceList'
import ReasoningTimeline from './ReasoningTimeline'
import { AssumptionsPanel, LimitationsPanel } from './AssumptionsPanel'
import { AlternativeFixes, RelatedIncidents, RelatedDocumentation } from './RelatedContext'
import { ProviderBadge, SourceIndicator, DifficultyIndicator, EstimatedFixTime } from './Badges'
import { BusinessImpactCard, TechnicalImpactCard, RecommendedFixCard, PreventionCard } from './ImpactCards'

/**
 * Renders a full AIResponse contract (see backend app/ai/contracts.py) —
 * the single component every AI-touching surface uses so the platform's AI
 * output looks and behaves consistently everywhere (Phase 1 requirement).
 *
 * `response` is expected to match AnalysisOut's shape: root_cause, severity,
 * business_impact, affected_services, fix, code_suggestion, prevention,
 * recovery_steps, eta, confidence, source, plus the Phase 1 contract fields
 * (what_happened, why_it_happened, technical_impact, alternative_fixes,
 * reasoning_summary, assumptions, limitations, related_incidents,
 * related_documentation, difficulty_level, estimated_fix_time, provider,
 * evidence).
 */
function AIResponseCard({ response, defaultReasoningOpen = false }) {
  const [reasoningOpen, setReasoningOpen] = useState(defaultReasoningOpen)
  if (!response) return null

  const {
    root_cause, business_impact, technical_impact, fix, code_suggestion, prevention,
    confidence, source, provider, difficulty_level, estimated_fix_time, eta,
    alternative_fixes, related_incidents, related_documentation,
    reasoning_summary, assumptions, limitations, evidence,
    what_happened, why_it_happened,
  } = response

  const hasReasoningDetail = Boolean(what_happened || why_it_happened || reasoning_summary || (evidence && evidence.length) || (assumptions && assumptions.length) || (limitations && limitations.length))

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <SourceIndicator source={source} />
        <ProviderBadge provider={provider || source} />
        <DifficultyIndicator level={difficulty_level} />
      </div>

      <div className="grid grid-cols-2 gap-4">
        <ConfidenceMeter score={confidence} />
        <div>
          <p className="text-xs text-slate-500 mb-1">Estimated resolution time</p>
          <EstimatedFixTime time={estimated_fix_time || eta} />
        </div>
      </div>

      <BusinessImpactCard text={business_impact} />
      <TechnicalImpactCard text={technical_impact} />

      <div>
        <p className="text-xs font-semibold text-cyan-400 uppercase tracking-wide mb-1.5">Root cause</p>
        <p className="text-sm text-slate-300 leading-relaxed">{root_cause}</p>
      </div>

      <RecommendedFixCard text={fix} />

      {code_suggestion && (
        <div>
          <p className="text-xs font-semibold text-violet-400 uppercase tracking-wide mb-1.5">Code suggestion</p>
          <pre className="mono text-xs bg-black/40 border border-white/10 rounded-xl p-4 overflow-x-auto text-slate-300">{code_suggestion}</pre>
        </div>
      )}

      <AlternativeFixes fixes={alternative_fixes} />
      <PreventionCard text={prevention} />

      {hasReasoningDetail && (
        <div className="border-t border-white/10 pt-4">
          <button
            onClick={() => setReasoningOpen((v) => !v)}
            className="w-full flex items-center justify-between text-xs font-semibold text-slate-400 uppercase tracking-wide hover:text-slate-200 transition-colors"
          >
            <span>Show reasoning, evidence &amp; limitations</span>
            {reasoningOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </button>
          {reasoningOpen && (
            <div className="mt-3 space-y-4">
              <ReasoningTimeline reasoningSummary={reasoning_summary} whatHappened={what_happened} whyItHappened={why_it_happened} />
              <EvidenceList evidence={evidence} />
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <AssumptionsPanel assumptions={assumptions} />
                <LimitationsPanel limitations={limitations} />
              </div>
            </div>
          )}
        </div>
      )}

      {(related_incidents?.length > 0 || related_documentation?.length > 0) && (
        <div className="border-t border-white/10 pt-4 space-y-3">
          <RelatedIncidents ids={related_incidents} />
          <RelatedDocumentation docs={related_documentation} />
        </div>
      )}
    </div>
  )
}

export default memo(AIResponseCard)
