import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  ResponsiveContainer, PieChart, Pie, Cell, BarChart, Bar, XAxis, YAxis,
  CartesianGrid, Tooltip, LineChart, Line, AreaChart, Area,
} from 'recharts'
import {
  Activity, AlertOctagon, AlertTriangle, ShieldAlert, CheckCircle2, Clock,
  Sparkles, Cpu, Zap, Server, ArrowUpRight, Wifi, WifiOff,
} from 'lucide-react'
import Card from '../components/Card'
import StatCard from '../components/StatCard'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import EmptyState from '../components/EmptyState'
import { useApi } from '../hooks/useApi'
import * as dashboardService from '../services/dashboardService'
import * as analyticsService from '../services/analyticsService'
import * as logsService from '../services/logsService'
import { LEVEL_COLORS } from '../utils/constants'
import { formatTime, formatDateTime } from '../utils/formatters'

// Mirrors the STATUS_STYLE / SEVERITY_STYLE conventions on InfrastructurePage
// so the dashboard summary reads as the same visual language, not a
// separate design.
const HEALTH_STYLE = {
  healthy: 'text-emerald-300 bg-emerald-500/10 border-emerald-500/20',
  degraded: 'text-amber-300 bg-amber-500/10 border-amber-500/20',
  unavailable: 'text-red-300 bg-red-500/10 border-red-500/20',
  no_connections: 'text-slate-400 bg-slate-500/10 border-slate-500/20',
}

const SEVERITY_DOT = { info: 'bg-cyan-400', warning: 'bg-amber-400', critical: 'bg-red-400' }

export default function DashboardPage() {
  const navigate = useNavigate()
  const [analyticsRange, setAnalyticsRange] = useState('weekly')
  const [feed, setFeed] = useState([])

  const stats = useApi(() => dashboardService.getStats(), [])
  const hourly = useApi(() => dashboardService.getHourlyTrend(), [])
  const weekly = useApi(() => dashboardService.getWeeklyTrend(), [])
  const monthly = useApi(() => dashboardService.getMonthlyTrend(), [])
  const rootCauses = useApi(() => analyticsService.getTopRootCauses(), [])
  const failingServices = useApi(() => analyticsService.getMostFailingServices(), [])
  const growth = useApi(() => analyticsService.getIncidentGrowth(), [])
  const recovery = useApi(() => analyticsService.getRecoveryTime(), [])
  const infra = useApi(() => dashboardService.getInfrastructureSummary(), [])

  const loadFeed = useCallback(async () => {
    try {
      const logs = await logsService.searchLogs({ limit: 12 })
      setFeed(logs)
    } catch {
      // Non-critical — the live feed just stays stale until the next poll.
    }
  }, [])

  useEffect(() => {
    loadFeed()
    const interval = setInterval(loadFeed, 12000)
    return () => clearInterval(interval)
  }, [loadFeed])

  if (stats.loading) return <LoadingState label="Loading dashboard..." />
  if (stats.error) return <ErrorState message={stats.error} onRetry={stats.refetch} />

  const s = stats.data
  const severityPie = [
    { name: 'CRITICAL', value: s.critical, color: LEVEL_COLORS.CRITICAL },
    { name: 'ERROR', value: s.errors, color: LEVEL_COLORS.ERROR },
    { name: 'WARNING', value: s.warnings, color: LEVEL_COLORS.WARNING },
    { name: 'INFO', value: Math.max(s.total_logs - s.critical - s.errors - s.warnings, 0), color: LEVEL_COLORS.INFO },
  ].filter((d) => d.value > 0)

  return (
    <div className="space-y-6 slide-in">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <StatCard icon={Activity} label="Total logs" value={s.total_logs} accent="cyan" />
        <StatCard icon={AlertOctagon} label="Critical errors" value={s.critical} accent="red" />
        <StatCard icon={AlertTriangle} label="Warnings" value={s.warnings} accent="amber" />
        <StatCard icon={ShieldAlert} label="Incidents" value={s.incidents} accent="violet" />
        <StatCard icon={CheckCircle2} label="Resolved" value={s.resolved} accent="emerald" />
        <StatCard icon={Clock} label="Pending" value={s.pending} accent="amber" />
        <StatCard icon={Sparkles} label="AI confidence" value={s.ai_confidence} suffix="%" accent="cyan" />
        <StatCard icon={Cpu} label="System health" value={s.system_health} suffix="%" accent="emerald" />
        <StatCard icon={Zap} label="Crash probability" value={s.crash_probability} suffix="%" accent="red" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <Card className="p-5 lg:col-span-2">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-sm font-semibold text-slate-200">Error trend — last 24 hours</h2>
            <span className="text-xs text-slate-500">by hour</span>
          </div>
          {hourly.loading ? (
            <LoadingState label="Loading trend..." />
          ) : (
            <div style={{ width: '100%', height: 260 }}>
              <ResponsiveContainer>
                <AreaChart data={hourly.data || []}>
                  <defs>
                    <linearGradient id="errGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#f59e0b" stopOpacity={0.5} />
                      <stop offset="100%" stopColor="#f59e0b" stopOpacity={0} />
                    </linearGradient>
                    <linearGradient id="warnGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#22d3ee" stopOpacity={0.4} />
                      <stop offset="100%" stopColor="#22d3ee" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="hour" stroke="#64748b" fontSize={11} />
                  <YAxis stroke="#64748b" fontSize={11} />
                  <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 12, fontSize: 12 }} />
                  <Area type="monotone" dataKey="errors" stroke="#f59e0b" fill="url(#errGrad)" strokeWidth={2} name="Errors" />
                  <Area type="monotone" dataKey="warnings" stroke="#22d3ee" fill="url(#warnGrad)" strokeWidth={2} name="Warnings" />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>

        <Card className="p-5">
          <h2 className="text-sm font-semibold text-slate-200 mb-4">Severity distribution</h2>
          <div style={{ width: '100%', height: 200 }}>
            <ResponsiveContainer>
              <PieChart>
                <Pie data={severityPie} dataKey="value" nameKey="name" innerRadius={45} outerRadius={80} paddingAngle={3}>
                  {severityPie.map((entry, i) => (
                    <Cell key={i} fill={entry.color} />
                  ))}
                </Pie>
                <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 12, fontSize: 12 }} />
              </PieChart>
            </ResponsiveContainer>
          </div>
          <div className="grid grid-cols-2 gap-2 mt-2">
            {severityPie.map((d) => (
              <div key={d.name} className="flex items-center gap-1.5 text-xs text-slate-400">
                <span className="w-2 h-2 rounded-full" style={{ background: d.color }} />
                {d.name} ({d.value})
              </div>
            ))}
          </div>
        </Card>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <Card className="p-5 lg:col-span-2">
          <h2 className="text-sm font-semibold text-slate-200 mb-4">Errors by service</h2>
          {failingServices.loading ? (
            <LoadingState label="Loading..." />
          ) : (
            <div style={{ width: '100%', height: 240 }}>
              <ResponsiveContainer>
                <BarChart data={failingServices.data || []}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="service" stroke="#64748b" fontSize={11} angle={-20} textAnchor="end" height={50} />
                  <YAxis stroke="#64748b" fontSize={11} />
                  <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 12, fontSize: 12 }} />
                  <Bar dataKey="errors" fill="#818cf8" radius={[8, 8, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>

        <Card className="p-5 flex flex-col">
          <h2 className="text-sm font-semibold text-slate-200 mb-3">Live activity feed</h2>
          <div className="space-y-2 overflow-y-auto max-h-[240px] pr-1">
            {feed.length === 0 && <p className="text-xs text-slate-500">Listening for events...</p>}
            {feed.map((f) => (
              <div key={f.id} className="flex items-start gap-2 text-xs slide-in">
                <span className="mt-0.5 w-1.5 h-1.5 rounded-full shrink-0" style={{ background: LEVEL_COLORS[f.level] }} />
                <div className="min-w-0">
                  <p className="text-slate-300 truncate">{f.message}</p>
                  <p className="text-slate-500 text-[10px]">
                    {f.service} · {formatTime(f.timestamp)}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </Card>
      </div>

      <Card className="p-5" data-testid="dashboard-infrastructure-section">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-2">
            <Server size={16} className="text-cyan-300" />
            <h2 className="text-sm font-semibold text-slate-200">Infrastructure</h2>
          </div>
          <button
            onClick={() => navigate('/infrastructure')}
            className="flex items-center gap-1 text-[11px] text-cyan-300 hover:text-cyan-200"
          >
            View details <ArrowUpRight size={12} />
          </button>
        </div>

        {infra.loading && <LoadingState label="Loading infrastructure status..." />}
        {infra.error && <ErrorState message={infra.error} onRetry={infra.refetch} />}

        {!infra.loading && !infra.error && infra.data && (
          infra.data.total_connections === 0 ? (
            <EmptyState
              icon={Server}
              title="No infrastructure connections yet"
              description="Connect Docker, Kubernetes, or a CI/CD provider on the Infrastructure page to see live health here."
            />
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div className="md:col-span-1 space-y-3">
                <span className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold border ${HEALTH_STYLE[infra.data.overall_health] || HEALTH_STYLE.no_connections}`}>
                  {infra.data.overall_health === 'unavailable' ? <WifiOff size={12} /> : <Wifi size={12} />}
                  {infra.data.overall_health.replace('_', ' ')}
                </span>
                <div className="grid grid-cols-2 gap-2">
                  <StatCard icon={CheckCircle2} label="Connected" value={infra.data.connected_sources} accent="emerald" />
                  <StatCard icon={AlertTriangle} label="Unavailable" value={infra.data.unavailable_sources} accent="red" />
                </div>
                <p className="text-[11px] text-slate-500">
                  Last synchronized: {infra.data.last_synchronized_at ? formatDateTime(infra.data.last_synchronized_at) : 'never'}
                </p>
              </div>

              <div className="md:col-span-2">
                <p className="text-xs font-semibold text-slate-400 mb-2">Recent critical events</p>
                {infra.data.recent_critical_events.length === 0 ? (
                  <p className="text-xs text-slate-500">No critical infrastructure events recorded.</p>
                ) : (
                  <div className="space-y-2">
                    {infra.data.recent_critical_events.map((ev) => (
                      <div key={ev.id} className="flex items-start gap-2 text-xs">
                        <span className={`mt-1 w-1.5 h-1.5 rounded-full shrink-0 ${SEVERITY_DOT[ev.severity] || 'bg-slate-400'}`} />
                        <div className="min-w-0">
                          <p className="text-slate-300 truncate">{ev.message || `${ev.event_type} on ${ev.resource || ev.source}`}</p>
                          <p className="text-slate-500 text-[10px]">
                            {ev.source} · {ev.resource || ev.connection_id} · {formatDateTime(ev.occurred_at)}
                          </p>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )
        )}
      </Card>

      <div>
        <h2 className="text-sm font-bold text-slate-200 uppercase tracking-wide mb-4">Advanced analytics</h2>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-6">
          <Card className="p-5 lg:col-span-2">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-sm font-semibold text-slate-200">
                {analyticsRange === 'weekly' ? 'Weekly errors' : 'Monthly errors'}
              </h3>
              <div className="flex gap-1.5">
                <button
                  onClick={() => setAnalyticsRange('weekly')}
                  className={`px-2.5 py-1 rounded-lg text-[11px] border ${analyticsRange === 'weekly' ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 text-slate-400'}`}
                >
                  Weekly
                </button>
                <button
                  onClick={() => setAnalyticsRange('monthly')}
                  className={`px-2.5 py-1 rounded-lg text-[11px] border ${analyticsRange === 'monthly' ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 text-slate-400'}`}
                >
                  Monthly
                </button>
              </div>
            </div>
            <div style={{ width: '100%', height: 220 }}>
              <ResponsiveContainer>
                <BarChart data={(analyticsRange === 'weekly' ? weekly.data : monthly.data) || []}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="label" stroke="#64748b" fontSize={11} />
                  <YAxis stroke="#64748b" fontSize={11} />
                  <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 12, fontSize: 12 }} />
                  <Bar dataKey="errors" fill="#f59e0b" radius={[8, 8, 0, 0]} name="Errors" />
                  {analyticsRange === 'weekly' && <Bar dataKey="warnings" fill="#22d3ee" radius={[8, 8, 0, 0]} name="Warnings" />}
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Card>

          <Card className="p-5">
            <h3 className="text-sm font-semibold text-slate-200 mb-4">Top root causes</h3>
            <div className="space-y-3">
              {(!rootCauses.data || rootCauses.data.length === 0) && (
                <p className="text-xs text-slate-500">No recurring root causes detected yet.</p>
              )}
              {(rootCauses.data || []).map((rc, i) => (
                <div key={rc.cause} className="flex items-center gap-3">
                  <span className="text-xs font-mono text-slate-500 w-4">{i + 1}</span>
                  <div className="flex-1 min-w-0">
                    <p className="text-xs text-slate-300 truncate">{rc.cause}</p>
                    <div className="h-1.5 rounded-full bg-white/10 mt-1 overflow-hidden">
                      <div
                        className="h-full bg-gradient-to-r from-amber-400 to-red-400"
                        style={{ width: `${(rc.count / rootCauses.data[0].count) * 100}%` }}
                      />
                    </div>
                  </div>
                  <span className="text-xs font-semibold text-slate-400">{rc.count}</span>
                </div>
              ))}
            </div>
          </Card>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <Card className="p-5">
            <h3 className="text-sm font-semibold text-slate-200 mb-4">Most failing services</h3>
            <div className="space-y-3">
              {(failingServices.data || []).map((svc, i) => (
                <div key={svc.service} className="flex items-center gap-3">
                  <span className="text-xs font-mono text-slate-500 w-4">{i + 1}</span>
                  <span className="text-xs text-slate-300 flex-1 truncate">{svc.service}</span>
                  <span className="text-xs font-semibold text-red-300">{svc.errors} errors</span>
                </div>
              ))}
            </div>
          </Card>

          <Card className="p-5">
            <h3 className="text-sm font-semibold text-slate-200 mb-3">Incident growth — last 14 days</h3>
            <div style={{ width: '100%', height: 160 }}>
              <ResponsiveContainer>
                <LineChart data={growth.data || []}>
                  <XAxis dataKey="label" stroke="#64748b" fontSize={9} interval={2} />
                  <YAxis stroke="#64748b" fontSize={10} />
                  <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 12, fontSize: 12 }} />
                  <Line type="monotone" dataKey="count" stroke="#a78bfa" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </Card>

          <Card className="p-5">
            <h3 className="text-sm font-semibold text-slate-200 mb-3">Recovery time (minutes)</h3>
            <div style={{ width: '100%', height: 160 }}>
              <ResponsiveContainer>
                <BarChart data={recovery.data || []}>
                  <XAxis dataKey="label" stroke="#64748b" fontSize={10} />
                  <YAxis stroke="#64748b" fontSize={10} />
                  <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 12, fontSize: 12 }} />
                  <Bar dataKey="minutes" fill="#34d399" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Card>
        </div>
      </div>
    </div>
  )
}
