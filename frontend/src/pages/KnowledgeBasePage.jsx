import { useState, useEffect, useCallback } from 'react'
import { Search, GitCompare, BookOpen, Sparkles } from 'lucide-react'
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis, Tooltip,
} from 'recharts'
import Card from '../components/Card'
import Badge from '../components/Badge'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import * as knowledgeBaseService from '../services/knowledgeBaseService'
import { formatDate } from '../utils/formatters'

export default function KnowledgeBasePage() {
  const [query, setQuery] = useState('')
  const [severityFilter, setSeverityFilter] = useState('ALL')
  const [mode, setMode] = useState('browse')
  const [compareIds, setCompareIds] = useState([])

  const [entries, setEntries] = useState([])
  const [compareEntries, setCompareEntries] = useState([])
  const [confidenceTrend, setConfidenceTrend] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [list, trend] = await Promise.all([
        knowledgeBaseService.listKnowledgeBase({ query, severity: severityFilter }),
        knowledgeBaseService.getConfidenceTrend(),
      ])
      setEntries(list)
      setConfidenceTrend(trend)
    } catch (err) {
      setError(err.message || 'Failed to load knowledge base')
    } finally {
      setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, severityFilter])

  useEffect(() => { load() }, [load])

  useEffect(() => {
    if (compareIds.length !== 2) {
      setCompareEntries([])
      return
    }
    knowledgeBaseService.compareEntries(compareIds).then(setCompareEntries).catch(() => setCompareEntries([]))
  }, [compareIds])

  const toggleCompare = (id) => {
    setCompareIds((ids) => {
      if (ids.includes(id)) return ids.filter((x) => x !== id)
      if (ids.length >= 2) return [ids[1], id]
      return [...ids, id]
    })
  }

  const avgConfidence = entries.length
    ? Math.round(entries.reduce((sum, k) => sum + k.confidence, 0) / entries.length)
    : 0

  if (loading && entries.length === 0) return <LoadingState label="Loading knowledge base..." />
  if (error) return <ErrorState message={error} onRetry={load} />

  return (
    <div className="space-y-5 slide-in">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h2 className="text-sm font-bold text-slate-200 uppercase tracking-wide">Knowledge base</h2>
          <p className="text-xs text-slate-500 mt-0.5">{entries.length} resolved incidents indexed for AI similarity matching</p>
        </div>
        <div className="flex gap-2">
          <button onClick={() => setMode('browse')} className={`px-3 py-1.5 rounded-lg text-xs border ${mode === 'browse' ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 text-slate-400'}`}>
            Browse
          </button>
          <button onClick={() => setMode('compare')} className={`px-3 py-1.5 rounded-lg text-xs border flex items-center gap-1.5 ${mode === 'compare' ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 text-slate-400'}`}>
            <GitCompare size={13} /> Compare {compareIds.length > 0 && `(${compareIds.length}/2)`}
          </button>
        </div>
      </div>

      <Card className="p-5">
        <div className="flex items-center justify-between mb-4">
          <p className="text-sm font-semibold text-slate-200 flex items-center gap-1.5"><Sparkles size={14} className="text-cyan-400" /> AI confidence dashboard</p>
          <div className="text-right">
            <p className="text-xl font-bold text-emerald-400">{avgConfidence}%</p>
            <p className="text-[10px] text-slate-500">average confidence across {entries.length} resolutions</p>
          </div>
        </div>
        {confidenceTrend.length > 1 && (
          <div style={{ width: '100%', height: 120 }}>
            <ResponsiveContainer>
              <LineChart data={confidenceTrend}>
                <XAxis dataKey="label" stroke="#64748b" fontSize={10} />
                <YAxis stroke="#64748b" fontSize={10} domain={[0, 100]} />
                <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 12, fontSize: 12 }} />
                <Line type="monotone" dataKey="confidence" stroke="#22d3ee" strokeWidth={2} dot={{ r: 3 }} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </Card>

      {mode === 'browse' && (
        <>
          <Card className="p-4 flex flex-col sm:flex-row gap-3">
            <div className="flex-1 relative">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" aria-hidden="true" />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                aria-label="Search knowledge base"
                placeholder="Search by service, error type, root cause, or tag..."
                className="w-full bg-white/5 border border-white/10 rounded-xl pl-9 pr-3 py-2 text-sm text-slate-200 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-cyan-500/40"
              />
            </div>
            <select value={severityFilter} onChange={(e) => setSeverityFilter(e.target.value)} className="bg-white/5 border border-white/10 rounded-xl px-3 py-2 text-sm text-slate-200" aria-label="Filter by severity">
              <option value="ALL">All severities</option>
              <option value="FATAL">Fatal</option>
              <option value="CRITICAL">Critical</option>
              <option value="ERROR">Error</option>
            </select>
          </Card>

          {entries.length === 0 && (
            <Card className="p-10 text-center">
              <BookOpen size={26} className="text-slate-500 mx-auto mb-2" />
              <p className="text-sm text-slate-400">No knowledge base entries match your search.</p>
            </Card>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {entries.map((k) => (
              <Card key={k.id} className="p-4">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-xs font-mono text-slate-500">{k.id} · {k.service}</span>
                  <Badge level={k.severity} />
                </div>
                <p className="text-sm font-semibold text-slate-200 mb-1">{k.title}</p>
                <p className="text-xs text-slate-400 leading-relaxed mb-2">{k.root_cause}</p>
                <p className="text-[11px] text-emerald-400 mb-2">Fix: {k.fix}</p>
                <div className="flex items-center justify-between text-[11px] text-slate-500">
                  <span>Resolved {formatDate(k.resolved_at)} · ETA {k.eta}</span>
                  <label className="flex items-center gap-1.5 cursor-pointer text-slate-400">
                    <input
                      type="checkbox"
                      checked={compareIds.includes(k.id)}
                      onChange={() => { toggleCompare(k.id); setMode('compare') }}
                      className="accent-cyan-500"
                    />
                    Compare
                  </label>
                </div>
              </Card>
            ))}
          </div>
        </>
      )}

      {mode === 'compare' && (
        <Card className="p-6">
          {compareEntries.length < 2 ? (
            <div className="text-center py-10">
              <GitCompare size={26} className="text-slate-500 mx-auto mb-2" />
              <p className="text-sm text-slate-400 mb-1">Select two incidents to compare</p>
              <p className="text-xs text-slate-500">Switch to Browse and check "Compare" on any two entries.</p>
              <div className="flex flex-wrap gap-2 justify-center mt-4 max-w-2xl mx-auto">
                {entries.slice(0, 8).map((k) => (
                  <button
                    key={k.id}
                    onClick={() => toggleCompare(k.id)}
                    className={`text-xs px-3 py-1.5 rounded-lg border ${compareIds.includes(k.id) ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 text-slate-400 hover:bg-white/5'}`}
                  >
                    {k.id} · {k.title}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-slate-500 uppercase tracking-wide">
                    <th className="py-2 pr-4 w-32">Field</th>
                    {compareEntries.map((e) => (
                      <th key={e.id} className="py-2 pr-4">
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-slate-400">{e.id}</span>
                          <Badge level={e.severity} />
                        </div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="align-top">
                  {[
                    ['Title', (e) => e.title],
                    ['Service', (e) => e.service],
                    ['Root cause', (e) => e.root_cause],
                    ['Fix applied', (e) => e.fix],
                    ['Recovery steps', (e) => (e.recovery_steps || []).join('; ') || '—'],
                    ['Resolution time', (e) => e.eta],
                    ['AI confidence', (e) => `${e.confidence}%`],
                    ['Resolved', (e) => formatDate(e.resolved_at)],
                    ['Tags', (e) => (e.tags || []).join(', ')],
                  ].map(([label, getter]) => (
                    <tr key={label} className="border-t border-white/10">
                      <td className="py-2.5 pr-4 text-xs font-semibold text-slate-400">{label}</td>
                      {compareEntries.map((e) => (
                        <td key={e.id} className="py-2.5 pr-4 text-sm text-slate-300 leading-relaxed">{getter(e)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
              <button onClick={() => setCompareIds([])} className="mt-4 text-xs px-3 py-1.5 rounded-lg border border-white/10 text-slate-400 hover:bg-white/5">
                Clear comparison
              </button>
            </div>
          )}
        </Card>
      )}
    </div>
  )
}
