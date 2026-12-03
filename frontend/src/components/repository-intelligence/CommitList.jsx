import { GitCommit } from 'lucide-react'

function formatDate(iso) {
  if (!iso) return 'unknown date'
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? 'unknown date' : d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}

export default function CommitList({ commits, showPath = false }) {
  if (!commits || commits.length === 0) {
    return <p className="text-xs text-slate-500 italic">No commit history cached yet.</p>
  }
  return (
    <div className="space-y-2">
      {commits.map((c, i) => (
        <div key={c.sha || i} className="p-2.5 rounded-lg border border-white/10 bg-white/[0.02]">
          <div className="flex items-start gap-2">
            <GitCommit size={13} className="text-slate-500 shrink-0 mt-0.5" />
            <div className="min-w-0 flex-1">
              <p className="text-xs text-slate-200 truncate">{c.message || '(no commit message)'}</p>
              <p className="text-[10px] text-slate-500 mt-0.5">
                {c.author_name || 'unknown'} · {formatDate(c.committed_at)}
                {showPath && c.path ? ` · ${c.path}` : ''}
              </p>
            </div>
            <span className="text-[10px] font-mono text-slate-600 shrink-0">{(c.sha || '').slice(0, 7)}</span>
          </div>
        </div>
      ))}
    </div>
  )
}
