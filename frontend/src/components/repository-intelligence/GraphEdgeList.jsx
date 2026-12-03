import { ArrowRight } from 'lucide-react'

/**
 * Renders a graph as a scannable edge list rather than an actual node-link
 * diagram — accurate, keyboard/screen-reader friendly, and avoids pulling
 * in a graph-layout dependency for what is fundamentally "which files/
 * symbols point at which other ones" data. Each edge is clickable when
 * `onSelect` is provided.
 */
export default function GraphEdgeList({ edges, emptyLabel, renderSource, renderTarget, renderMeta, onSelect }) {
  if (!edges || edges.length === 0) {
    return <p className="text-xs text-slate-500 italic">{emptyLabel || 'No relationships detected yet.'}</p>
  }
  return (
    <div className="space-y-1.5 max-h-96 overflow-auto">
      {edges.map((edge, i) => {
        const content = (
          <div className="flex items-center gap-2 min-w-0">
            <span className="text-xs text-slate-200 font-mono truncate">{renderSource(edge)}</span>
            <ArrowRight size={12} className="text-slate-600 shrink-0" />
            <span className="text-xs text-slate-300 font-mono truncate">{renderTarget(edge)}</span>
            {renderMeta && <span className="text-[10px] text-slate-500 ml-auto shrink-0">{renderMeta(edge)}</span>}
          </div>
        )
        return onSelect ? (
          <button
            key={i}
            onClick={() => onSelect(edge)}
            className="w-full text-left p-2 rounded-lg border border-white/10 bg-white/[0.02] hover:border-cyan-500/30 transition-colors"
          >
            {content}
          </button>
        ) : (
          <div key={i} className="p-2 rounded-lg border border-white/10 bg-white/[0.02]">
            {content}
          </div>
        )
      })}
    </div>
  )
}
