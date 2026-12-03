import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, LineChart, Line, Legend,
} from 'recharts'
import {
  ShieldAlert, TrendingUp, TrendingDown, Minus, HelpCircle, RefreshCcw, Boxes, AlertOctagon,
  Network, Lightbulb, Lock, Info,
} from 'lucide-react'
import LoadingState from '../LoadingState'
import EmptyState from '../EmptyState'

const SEVERITY_STYLES = {
  critical: 'bg-red-600/20 border-red-600/40 text-red-300',
  high: 'bg-red-500/15 border-red-500/30 text-red-300',
  medium: 'bg-amber-500/15 border-amber-500/30 text-amber-300',
  low: 'bg-cyan-500/15 border-cyan-500/30 text-cyan-300',
  info: 'bg-white/5 border-white/10 text-slate-400',
}

const SCORE_RING_STYLES = {
  critical: 'text-red-400 border-red-600/40 bg-red-600/10',
  high: 'text-red-400 border-red-500/30 bg-red-500/10',
  medium: 'text-amber-400 border-amber-500/30 bg-amber-500/10',
  low: 'text-emerald-400 border-emerald-500/30 bg-emerald-500/10',
}

const TREND_ICONS = { accelerating: TrendingUp, cooling: TrendingDown, steady: Minus, unknown: HelpCircle }
const TREND_COLORS = {
  accelerating: 'text-red-400', cooling: 'text-emerald-400', steady: 'text-slate-400', unknown: 'text-slate-600',
}

function SeverityBadge({ severity }) {
  return (
    <span className={`shrink-0 px-1.5 py-0.5 rounded-md border text-[9px] font-semibold uppercase tracking-wide ${SEVERITY_STYLES[severity] || SEVERITY_STYLES.info}`}>
      {severity}
    </span>
  )
}

function TrendBadge({ trend }) {
  const Icon = TREND_ICONS[trend] || HelpCircle
  return (
    <span className={`flex items-center gap-1 text-[10px] font-medium ${TREND_COLORS[trend] || 'text-slate-500'}`}>
      <Icon size={11} /> {trend}
    </span>
  )
}

function RiskFileList({ items, repoId, onOpenFile, emptyText }) {
  if (!items.length) return <p className="text-[11px] text-slate-600 italic">{emptyText}</p>
  return (
    <div className="space-y-1 max-h-72 overflow-auto">
      {items.map((item) => (
        <button
          key={item.file_id || item.path}
          onClick={() => onOpenFile(repoId, item.path, null, '')}
          className="w-full flex items-center justify-between text-left p-1.5 rounded-lg border border-white/10 bg-white/[0.02] hover:border-red-500/30 text-[11px]"
        >
          <span className="font-mono text-slate-300 truncate">{item.path}</span>
          <span className="flex items-center gap-2 shrink-0 ml-2">
            <span className="text-slate-500">{item.failure_probability}%</span>
            <SeverityBadge severity={item.severity} />
          </span>
        </button>
      ))}
    </div>
  )
}

/** Small, reusable stat tile. */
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

export default function PredictionDashboard({ prediction, loading, repoId, onOpenFile, onRefresh, refreshing }) {
  if (loading) return <LoadingState label="Predicting incident risk..." />
  if (!prediction) return null

  const {
    repository_risk: repoRisk, file_risks: fileRisks, module_risks: moduleRisks,
    predicted_incidents: incidents, hotspot_predictions: hotspots, dependency_risks: depRisks,
    trends, security_findings: security, recommendations,
  } = prediction

  if (repoRisk.note) {
    return <EmptyState title="No indexed files yet" description={repoRisk.note} />
  }

  const moduleChartData = moduleRisks.slice(0, 8).map((m) => ({
    module: m.module.split('/').pop(), fullModule: m.module, average_risk_score: m.average_risk_score,
  }))

  const trendChartData = trends.commit_activity.map((p) => ({
    week: new Date(p.period_start).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }),
    commits: p.commit_count,
    bugfix_commits: p.bugfix_commit_count,
  }))

  const criticalHighCount = fileRisks.filter((f) => f.severity === 'critical' || f.severity === 'high').length

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between gap-3">
        <p className="text-[11px] text-slate-500">{prediction.disclaimer}</p>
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

      {/* Repository risk score + overview */}
      <div className="grid grid-cols-1 md:grid-cols-5 gap-3">
        <div className={`md:col-span-1 p-4 rounded-lg border flex flex-col items-center justify-center text-center ${SCORE_RING_STYLES[repoRisk.severity] || SCORE_RING_STYLES.low}`}>
          <p className="text-[10px] uppercase tracking-wide opacity-80 mb-1">Repo risk</p>
          <p className="text-3xl font-bold leading-none">{repoRisk.score}</p>
          <p className="text-xs mt-1 uppercase opacity-80">{repoRisk.severity}</p>
        </div>
        <div className="md:col-span-4 grid grid-cols-2 sm:grid-cols-4 gap-3">
          <MetricTile icon={ShieldAlert} label="Critical/high files" value={criticalHighCount} accent="text-red-400" />
          <MetricTile icon={AlertOctagon} label="Predicted incidents" value={incidents.length} accent="text-orange-400" />
          <MetricTile icon={Boxes} label="Modules tracked" value={moduleRisks.length} />
          <MetricTile icon={Lock} label="Security findings" value={security.length} accent="text-violet-400" />
        </div>
      </div>

      {/* Repository risk factor breakdown */}
      {repoRisk.factors.length > 0 && (
        <div>
          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Risk score breakdown</p>
          <div className="space-y-1">
            {repoRisk.factors.map((f) => (
              <div key={f.factor} className="flex items-center justify-between p-1.5 rounded-lg border border-white/10 bg-white/[0.02] text-[11px]">
                <span className="text-slate-300">{f.detail}</span>
                <span className="text-red-400 shrink-0 ml-2">+{f.points}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Module risk chart */}
      <div>
        <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
          <Boxes size={11} /> Highest-risk modules
        </p>
        {moduleChartData.length === 0 ? (
          <p className="text-[11px] text-slate-600 italic">No modules scored yet.</p>
        ) : (
          <div style={{ width: '100%', height: Math.max(moduleChartData.length * 32, 120) }}>
            <ResponsiveContainer>
              <BarChart data={moduleChartData} layout="vertical" margin={{ left: 8, right: 16 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" horizontal={false} />
                <XAxis type="number" stroke="#64748b" fontSize={10} domain={[0, 100]} />
                <YAxis type="category" dataKey="module" stroke="#64748b" fontSize={10} width={120} />
                <Tooltip
                  contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 12, fontSize: 11 }}
                  formatter={(value) => [`${value}`, 'Avg. risk score']}
                  labelFormatter={(_, payload) => payload?.[0]?.payload?.fullModule || ''}
                />
                <Bar dataKey="average_risk_score" fill="#f87171" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      {/* Commit / bug-fix activity trend */}
      <div>
        <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
          <TrendingUp size={11} /> Commit &amp; fix-commit activity trend
        </p>
        {!trends.commit_data_available ? (
          <p className="text-[11px] text-slate-600 italic">No commit history cached yet — sync commit history from the Hotspots tab to enable trend prediction.</p>
        ) : (
          <div style={{ width: '100%', height: 160 }}>
            <ResponsiveContainer>
              <LineChart data={trendChartData} margin={{ left: 0, right: 16, top: 8 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="week" stroke="#64748b" fontSize={10} />
                <YAxis stroke="#64748b" fontSize={10} allowDecimals={false} />
                <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 12, fontSize: 11 }} />
                <Legend wrapperStyle={{ fontSize: 10 }} />
                <Line type="monotone" dataKey="commits" name="Commits" stroke="#60a5fa" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="bugfix_commits" name="Fix-shaped commits" stroke="#fb923c" strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
        {trends.accelerating_files.length > 0 && (
          <div className="mt-2">
            <p className="text-[10px] text-slate-500 uppercase tracking-wide mb-1">Accelerating churn</p>
            <div className="flex flex-wrap gap-1.5">
              {trends.accelerating_files.map((f) => (
                <button
                  key={f.file_id}
                  onClick={() => onOpenFile(repoId, f.path, null, '')}
                  className="flex items-center gap-1 px-1.5 py-0.5 rounded-md bg-red-500/10 border border-red-500/20 text-[10px] font-mono text-red-300 hover:bg-red-500/20"
                >
                  <TrendingUp size={9} /> {f.path.split('/').pop()}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Predicted incidents */}
      <div>
        <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
          <AlertOctagon size={11} /> Predicted incident candidates
        </p>
        {incidents.length === 0 ? (
          <p className="text-[11px] text-slate-600 italic">No files currently show elevated failure risk.</p>
        ) : (
          <div className="space-y-1.5">
            {incidents.slice(0, 10).map((inc) => (
              <div key={inc.file_id} className="p-2.5 rounded-lg border border-white/10 bg-white/[0.02]">
                <div className="flex items-center justify-between gap-2 mb-1">
                  <button onClick={() => onOpenFile(repoId, inc.path, null, '')} className="font-mono text-xs text-slate-200 truncate hover:text-cyan-300">
                    {inc.path}
                  </button>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="text-[10px] text-slate-500">confidence {inc.confidence}%</span>
                    <SeverityBadge severity={inc.severity} />
                  </div>
                </div>
                <p className="text-[11px] text-slate-500 mb-1">{inc.predicted_window}</p>
                <div className="flex flex-wrap gap-1">
                  {inc.recommended_actions.map((a, i) => (
                    <span key={i} className="px-1.5 py-0.5 rounded-md bg-white/5 border border-white/10 text-[10px] text-slate-400">{a}</span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* File risk + dependency risk lists */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div>
          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Highest failure probability</p>
          <RiskFileList items={fileRisks} repoId={repoId} onOpenFile={onOpenFile} emptyText="No files scored yet." />
        </div>
        <div>
          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
            <Network size={11} /> Dependency blast-radius risk
          </p>
          {depRisks.length === 0 ? (
            <p className="text-[11px] text-slate-600 italic">No dependency-linked risk found.</p>
          ) : (
            <div className="space-y-1 max-h-72 overflow-auto">
              {depRisks.map((d) => (
                <button
                  key={d.file_id}
                  onClick={() => onOpenFile(repoId, d.path, null, '')}
                  className="w-full flex items-center justify-between text-left p-1.5 rounded-lg border border-white/10 bg-white/[0.02] hover:border-violet-500/30 text-[11px]"
                >
                  <span className="font-mono text-slate-300 truncate">{d.path}</span>
                  <span className="text-slate-500 shrink-0 ml-2">{d.dependents} dependents · {d.dependency_risk_score} pts</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Hotspot trend table */}
      <div>
        <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Hotspot churn trend</p>
        {hotspots.hotspots.length === 0 ? (
          <p className="text-[11px] text-slate-600 italic">No hotspots detected.</p>
        ) : (
          <div className="space-y-1 max-h-64 overflow-auto">
            {hotspots.hotspots.slice(0, 12).map((h) => (
              <div key={h.file_id} className="flex items-center justify-between p-1.5 rounded-lg border border-white/10 bg-white/[0.02] text-[11px]">
                <span className="font-mono text-slate-300 truncate">{h.path}</span>
                <div className="flex items-center gap-3 shrink-0 ml-2">
                  <span className="text-slate-500">{h.risk_score} pts</span>
                  <TrendBadge trend={h.trend} />
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Security findings */}
      <div>
        <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
          <Lock size={11} /> Security signal scan
        </p>
        {security.length === 0 ? (
          <p className="text-[11px] text-slate-600 italic">No risky lexical patterns detected.</p>
        ) : (
          <div className="space-y-1 max-h-56 overflow-auto">
            {security.map((s, i) => (
              <button
                key={i}
                onClick={() => onOpenFile(repoId, s.path, s.line_number, '')}
                className="w-full flex items-center justify-between text-left p-1.5 rounded-lg border border-red-500/20 bg-red-500/[0.03] hover:border-red-500/40 text-[11px]"
              >
                <span className="text-slate-300 truncate">{s.description}</span>
                <span className="text-slate-500 shrink-0 ml-2 font-mono">{s.path.split('/').pop()}:{s.line_number}</span>
              </button>
            ))}
          </div>
        )}
        <p className="text-[10px] text-slate-600 italic mt-1 flex items-center gap-1"><Info size={10} /> Pattern match, not a confirmed vulnerability — verify each manually.</p>
      </div>

      {/* Recommendations */}
      <div>
        <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
          <Lightbulb size={11} /> Prediction-driven recommendations
        </p>
        <div className="space-y-1.5">
          {recommendations.map((r) => (
            <div key={r.title} className="p-2.5 rounded-lg border border-white/10 bg-white/[0.02]">
              <div className="flex items-center gap-2 mb-1">
                <SeverityBadge severity={r.severity} />
                <span className="text-[9px] uppercase tracking-wide text-slate-600">{r.category}</span>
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
