import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, PieChart, Pie, Cell,
} from 'recharts'
import {
  FileCode2, Hash, Layers, Gauge, AlertTriangle, RefreshCcw, Copy, Ghost, Flame, Network, Lightbulb,
} from 'lucide-react'
import LoadingState from '../LoadingState'
import EmptyState from '../EmptyState'

const PIE_COLORS = ['#22d3ee', '#a78bfa', '#fb923c', '#34d399', '#f472b6', '#fbbf24', '#60a5fa', '#f87171']

const SEVERITY_STYLES = {
  high: 'bg-red-500/15 border-red-500/30 text-red-300',
  medium: 'bg-amber-500/15 border-amber-500/30 text-amber-300',
  low: 'bg-cyan-500/15 border-cyan-500/30 text-cyan-300',
  info: 'bg-white/5 border-white/10 text-slate-400',
}

const GRADE_STYLES = {
  A: 'text-emerald-400 border-emerald-500/30 bg-emerald-500/10',
  B: 'text-cyan-400 border-cyan-500/30 bg-cyan-500/10',
  C: 'text-amber-400 border-amber-500/30 bg-amber-500/10',
  D: 'text-orange-400 border-orange-500/30 bg-orange-500/10',
  F: 'text-red-400 border-red-500/30 bg-red-500/10',
  'N/A': 'text-slate-400 border-white/10 bg-white/5',
}

/** Small, reusable stat tile — used throughout this dashboard. */
function MetricTile({ icon: Icon, label, value, accent = 'text-cyan-400' }) {
  return (
    <div className="p-3 rounded-lg border border-white/10 bg-white/[0.02]">
      <div className="flex items-center gap-1.5 mb-1">
        <Icon size={12} className={accent} />
        <p className="text-[10px] text-slate-500 uppercase tracking-wide truncate">{label}</p>
      </div>
      <p className="text-lg font-semibold text-slate-200">{value}</p>
    </div>
  )
}

/** Reusable ranked list — path + a right-aligned metric, click-to-open. */
function RankedFileList({ items, repoId, onOpenFile, valueKey, valueLabel, emptyText, accentClass = 'hover:border-cyan-500/30' }) {
  if (!items.length) return <p className="text-[11px] text-slate-600 italic">{emptyText}</p>
  return (
    <div className="space-y-1 max-h-64 overflow-auto">
      {items.map((item) => (
        <button
          key={item.file_id || item.path}
          onClick={() => onOpenFile(repoId, item.path, null, '')}
          className={`w-full flex items-center justify-between text-left p-1.5 rounded-lg border border-white/10 bg-white/[0.02] text-[11px] ${accentClass}`}
        >
          <span className="font-mono text-slate-300 truncate">{item.path}</span>
          <span className="text-slate-500 shrink-0 ml-2">{item[valueKey]} {valueLabel}</span>
        </button>
      ))}
    </div>
  )
}

function SeverityBadge({ severity }) {
  return (
    <span className={`shrink-0 px-1.5 py-0.5 rounded-md border text-[9px] font-semibold uppercase tracking-wide ${SEVERITY_STYLES[severity] || SEVERITY_STYLES.info}`}>
      {severity}
    </span>
  )
}

export default function HealthDashboard({ health, loading, repoId, onOpenFile, onRefresh, refreshing }) {
  if (loading) return <LoadingState label="Computing repository health..." />
  if (!health) return null

  const { metrics, quality_score: score, dependency_density: density } = health

  if (metrics.file_count === 0) {
    return (
      <EmptyState
        title="No indexed files yet"
        description="Sync this repository first — the health dashboard is computed from indexed files, symbols, and dependencies."
      />
    )
  }

  const languagePie = Object.entries(metrics.language_breakdown)
    .map(([name, value]) => ({ name, value }))
    .sort((a, b) => b.value - a.value)

  const hotspotChartData = health.hotspots.hotspots.slice(0, 8).map((h) => ({
    path: h.path.split('/').pop(),
    fullPath: h.path,
    risk_score: h.risk_score,
  }))

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <p className="text-[11px] text-slate-500">
          Computed from indexed files, symbols, and dependencies — no external analysis service.
        </p>
        {onRefresh && (
          <button
            onClick={onRefresh}
            disabled={refreshing}
            className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white/5 border border-white/10 text-slate-300 text-[11px] font-medium hover:bg-white/10 disabled:opacity-40 shrink-0"
          >
            <RefreshCcw size={11} className={refreshing ? 'animate-spin' : ''} />
            Refresh
          </button>
        )}
      </div>

      {/* Quality score + overview */}
      <div className="grid grid-cols-1 md:grid-cols-5 gap-3">
        <div className={`md:col-span-1 p-4 rounded-lg border flex flex-col items-center justify-center text-center ${GRADE_STYLES[score.grade] || GRADE_STYLES['N/A']}`}>
          <p className="text-[10px] uppercase tracking-wide opacity-80 mb-1">Quality score</p>
          <p className="text-3xl font-bold leading-none">{score.grade}</p>
          <p className="text-xs mt-1 opacity-80">{score.score}/100</p>
        </div>
        <div className="md:col-span-4 grid grid-cols-2 sm:grid-cols-4 gap-3">
          <MetricTile icon={FileCode2} label="Files" value={metrics.file_count} />
          <MetricTile icon={Hash} label="Symbols" value={metrics.symbol_count} />
          <MetricTile icon={Layers} label="Total lines" value={metrics.total_lines.toLocaleString()} />
          <MetricTile icon={Gauge} label="Avg lines / file" value={metrics.average_lines_per_file} />
        </div>
      </div>

      {/* Quality score breakdown */}
      {score.factors.length > 0 && (
        <div>
          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Score breakdown</p>
          <div className="space-y-1">
            {score.factors.filter((f) => f.points > 0).map((f) => (
              <div key={f.factor} className="flex items-center justify-between p-1.5 rounded-lg border border-white/10 bg-white/[0.02] text-[11px]">
                <span className="text-slate-300">{f.detail}</span>
                <span className="text-red-400 shrink-0 ml-2">-{f.points}</span>
              </div>
            ))}
            {score.factors.every((f) => f.points === 0) && (
              <p className="text-[11px] text-slate-600 italic">No penalties — every tracked signal is clean.</p>
            )}
          </div>
        </div>
      )}

      {/* Language breakdown + dependency density */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div>
          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Language breakdown</p>
          <div className="flex items-center gap-3">
            <div style={{ width: 110, height: 110 }} className="shrink-0">
              <ResponsiveContainer>
                <PieChart>
                  <Pie data={languagePie} dataKey="value" nameKey="name" innerRadius={30} outerRadius={52} paddingAngle={2}>
                    {languagePie.map((entry, i) => (
                      <Cell key={entry.name} fill={PIE_COLORS[i % PIE_COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 12, fontSize: 11 }} />
                </PieChart>
              </ResponsiveContainer>
            </div>
            <div className="flex-1 space-y-1 min-w-0">
              {languagePie.map((d, i) => (
                <div key={d.name} className="flex items-center gap-1.5 text-[11px] text-slate-400 truncate">
                  <span className="w-2 h-2 rounded-full shrink-0" style={{ background: PIE_COLORS[i % PIE_COLORS.length] }} />
                  <span className="truncate">{d.name}</span>
                  <span className="text-slate-600 shrink-0">({d.value})</span>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div>
          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
            <Network size={11} /> Dependency density
          </p>
          <div className="grid grid-cols-2 gap-2 mb-2">
            <MetricTile icon={Network} label="Resolved edges" value={density.resolved_edge_count} />
            <MetricTile icon={Network} label="Avg deps / file" value={density.average_dependencies_per_file} />
          </div>
          <p className="text-[10px] text-slate-600 mb-1.5">Most connected files</p>
          {density.most_connected_files.length === 0 ? (
            <p className="text-[11px] text-slate-600 italic">No resolved dependency edges yet.</p>
          ) : (
            <div className="space-y-1 max-h-32 overflow-auto">
              {density.most_connected_files.slice(0, 5).map((f) => (
                <button
                  key={f.path}
                  onClick={() => onOpenFile(repoId, f.path, null, '')}
                  className="w-full flex items-center justify-between text-left p-1.5 rounded-lg border border-white/10 bg-white/[0.02] hover:border-cyan-500/30 text-[11px]"
                >
                  <span className="font-mono text-slate-300 truncate">{f.path}</span>
                  <span className="text-slate-500 shrink-0 ml-2">{f.in_degree} in / {f.out_degree} out</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Largest / most complex files */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div>
          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Largest files</p>
          <RankedFileList
            items={health.largest_files} repoId={repoId} onOpenFile={onOpenFile}
            valueKey="lines_of_code" valueLabel="lines" emptyText="No files indexed."
          />
        </div>
        <div>
          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Most complex files</p>
          <RankedFileList
            items={health.most_complex_files} repoId={repoId} onOpenFile={onOpenFile}
            valueKey="complexity_score" valueLabel="pts" emptyText="No files with content indexed."
            accentClass="hover:border-orange-500/30"
          />
        </div>
      </div>

      {/* Circular dependencies */}
      <div>
        <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
          <AlertTriangle size={11} /> Circular dependencies
        </p>
        {health.circular_dependencies.length === 0 ? (
          <p className="text-[11px] text-slate-600 italic">None detected.</p>
        ) : (
          <div className="space-y-1.5">
            {health.circular_dependencies.map((c, i) => (
              <div key={i} className="p-2 rounded-lg border border-red-500/20 bg-red-500/[0.04] text-[11px] text-slate-300 font-mono truncate">
                {c.files.join('  →  ')}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Duplicate / unused / dead symbols */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div>
          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
            <Copy size={11} /> Duplicate symbols
          </p>
          {health.duplicate_symbols.length === 0 ? (
            <p className="text-[11px] text-slate-600 italic">No duplicate declarations found.</p>
          ) : (
            <div className="space-y-1 max-h-48 overflow-auto">
              {health.duplicate_symbols.map((d) => (
                <div key={`${d.name}-${d.kind}`} className="p-1.5 rounded-lg border border-white/10 bg-white/[0.02] text-[11px]">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-slate-300 truncate">{d.name}</span>
                    <span className="text-slate-500 shrink-0 ml-2">×{d.occurrence_count}</span>
                  </div>
                  <p className="text-[10px] text-slate-600 truncate">{d.locations.map((l) => l.file_path).join(', ')}</p>
                </div>
              ))}
            </div>
          )}
        </div>

        <div>
          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
            <Ghost size={11} /> Unused symbols
          </p>
          {health.unused_symbols.length === 0 ? (
            <p className="text-[11px] text-slate-600 italic">No unused symbols found.</p>
          ) : (
            <div className="space-y-1 max-h-48 overflow-auto">
              {health.unused_symbols.map((u) => (
                <button
                  key={u.symbol_id}
                  onClick={() => onOpenFile(repoId, u.file_path, u.line_number, '')}
                  className="w-full flex items-center justify-between text-left p-1.5 rounded-lg border border-white/10 bg-white/[0.02] hover:border-violet-500/30 text-[11px]"
                >
                  <span className="font-mono text-slate-300 truncate">{u.name} <span className="text-slate-600">({u.kind})</span></span>
                  <span className="text-slate-500 shrink-0 ml-2">{u.file_path.split('/').pop()}</span>
                </button>
              ))}
            </div>
          )}
        </div>

        <div>
          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
            <Ghost size={11} /> Dead symbols
          </p>
          {health.dead_symbols.length === 0 ? (
            <p className="text-[11px] text-slate-600 italic">No dead functions/methods found.</p>
          ) : (
            <div className="space-y-1 max-h-48 overflow-auto">
              {health.dead_symbols.map((d) => (
                <button
                  key={d.symbol_id}
                  onClick={() => onOpenFile(repoId, d.file_path, d.line_number, '')}
                  className="w-full flex items-center justify-between text-left p-1.5 rounded-lg border border-white/10 bg-white/[0.02] hover:border-red-500/30 text-[11px]"
                >
                  <span className="font-mono text-slate-300 truncate">{d.name} <span className="text-slate-600">({d.kind})</span></span>
                  <span className="text-slate-500 shrink-0 ml-2">{d.file_path.split('/').pop()}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Hotspot visualization */}
      <div>
        <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
          <Flame size={11} /> Risk hotspots
        </p>
        {!health.hotspots.commit_data_available && (
          <p className="text-[10px] text-slate-600 italic mb-1.5">
            No commit history cached yet — ranked by complexity and dependents only. Sync commit history from the Hotspots tab for a fuller picture.
          </p>
        )}
        {hotspotChartData.length === 0 ? (
          <p className="text-[11px] text-slate-600 italic">No risk signals detected.</p>
        ) : (
          <div style={{ width: '100%', height: Math.max(hotspotChartData.length * 32, 120) }}>
            <ResponsiveContainer>
              <BarChart data={hotspotChartData} layout="vertical" margin={{ left: 8, right: 16 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" horizontal={false} />
                <XAxis type="number" stroke="#64748b" fontSize={10} domain={[0, 100]} />
                <YAxis type="category" dataKey="path" stroke="#64748b" fontSize={10} width={110} />
                <Tooltip
                  contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 12, fontSize: 11 }}
                  formatter={(value) => [`${value}`, 'Risk score']}
                  labelFormatter={(_, payload) => payload?.[0]?.payload?.fullPath || ''}
                />
                <Bar dataKey="risk_score" fill="#fb923c" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      {/* Recommendations */}
      <div>
        <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
          <Lightbulb size={11} /> Health recommendations
        </p>
        <div className="space-y-1.5">
          {health.recommendations.map((r) => (
            <div key={r.title} className="p-2.5 rounded-lg border border-white/10 bg-white/[0.02]">
              <div className="flex items-center gap-2 mb-1">
                <SeverityBadge severity={r.severity} />
                <p className="text-xs text-slate-200 font-medium truncate">{r.title}</p>
              </div>
              <p className="text-[11px] text-slate-500">{r.description}</p>
              {r.related_paths.length > 0 && (
                <div className="flex flex-wrap gap-1 mt-1.5">
                  {r.related_paths.map((p) => (
                    <button
                      key={p}
                      onClick={() => onOpenFile(repoId, p, null, '')}
                      className="px-1.5 py-0.5 rounded-md bg-white/5 border border-white/10 text-[10px] font-mono text-slate-400 hover:border-cyan-500/30"
                    >
                      {p}
                    </button>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
