import { useState, useEffect, useCallback } from 'react'
import { HeartPulse, Wifi, Database, Cpu, HardDrive, Server } from 'lucide-react'
import Card from '../components/Card'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import * as systemHealthService from '../services/systemHealthService'
import { formatDuration } from '../utils/formatters'

const POLL_MS = 5000

const STATUS_STYLES = {
  healthy: { dot: 'bg-emerald-400', badge: 'bg-emerald-500/15 text-emerald-300' },
  degraded: { dot: 'bg-amber-400', badge: 'bg-amber-500/15 text-amber-300' },
  unhealthy: { dot: 'bg-red-400', badge: 'bg-red-500/15 text-red-300' },
  not_configured: { dot: 'bg-slate-500', badge: 'bg-slate-500/15 text-slate-400' },
  disabled: { dot: 'bg-slate-500', badge: 'bg-slate-500/15 text-slate-400' },
}

function statusStyle(status) {
  return STATUS_STYLES[status] || STATUS_STYLES.not_configured
}

function HealthGauge({ label, value, unit = '%', icon: Icon, warnAt = 75, critAt = 90 }) {
  const color = value >= critAt ? '#f87171' : value >= warnAt ? '#f59e0b' : '#34d399'
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <Icon size={16} className="text-slate-400" />
          <p className="text-xs font-semibold text-slate-400">{label}</p>
        </div>
        <span className="text-sm font-bold" style={{ color }}>{value}{unit}</span>
      </div>
      <div className="h-2 rounded-full bg-white/10 overflow-hidden">
        <div className="h-full rounded-full transition-all duration-500" style={{ width: `${Math.min(value, 100)}%`, background: color }} />
      </div>
    </Card>
  )
}

export default function SystemHealthPage() {
  const [health, setHealth] = useState(null)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    try {
      const data = await systemHealthService.getSystemHealth()
      setHealth(data)
      setError(null)
    } catch (err) {
      setError(err.message || 'Failed to load system health')
    }
  }, [])

  useEffect(() => {
    load()
    const interval = setInterval(load, POLL_MS)
    return () => clearInterval(interval)
  }, [load])

  if (!health && error) return <ErrorState message={error} onRetry={load} />
  if (!health) return <LoadingState label="Loading system health..." />

  const apiLatencyKnown = health.api_latency_ms != null
  const dbStyle = statusStyle(health.db_status)

  return (
    <div className="space-y-6 slide-in">
      {error && <ErrorState message={error} onRetry={load} />}

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Card className="p-5 flex items-center gap-4">
          <div className="w-12 h-12 rounded-2xl bg-emerald-500/10 flex items-center justify-center">
            <HeartPulse size={22} className="text-emerald-400" />
          </div>
          <div>
            <p className="text-2xl font-bold text-white">{formatDuration(health.uptime_seconds)}</p>
            <p className="text-xs text-slate-500">Process uptime</p>
          </div>
        </Card>
        <Card className="p-5 flex items-center gap-4">
          <div className="w-12 h-12 rounded-2xl bg-cyan-500/10 flex items-center justify-center">
            <Wifi size={22} className="text-cyan-400" />
          </div>
          <div>
            <p className="text-2xl font-bold text-white">
              {apiLatencyKnown ? `${Math.round(health.api_latency_ms)}ms` : '—'}
            </p>
            <p className="text-xs text-slate-500">Recent API latency</p>
          </div>
        </Card>
        <Card className="p-5 flex items-center gap-4">
          <div className={`w-12 h-12 rounded-2xl flex items-center justify-center ${dbStyle.badge}`}>
            <Database size={22} />
          </div>
          <div>
            <p className="text-2xl font-bold text-white">
              {health.db_latency_ms != null ? `${Math.round(health.db_latency_ms)}ms` : '—'}
            </p>
            <p className="text-xs text-slate-500">
              Database latency <span className={`ml-1 px-1.5 py-0.5 rounded-full text-[10px] font-medium ${dbStyle.badge}`}>{health.db_status}</span>
            </p>
          </div>
        </Card>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <HealthGauge label="CPU usage" value={Math.round(health.cpu_pct)} icon={Cpu} />
        <HealthGauge label="Memory usage" value={Math.round(health.memory_pct)} icon={HardDrive} />
        <HealthGauge label="Disk usage" value={Math.round(health.disk_pct)} icon={Server} warnAt={80} critAt={92} />
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs text-slate-500">
        <Card className="p-4">
          Memory: {health.memory_used_mb.toLocaleString()} MB / {health.memory_total_mb.toLocaleString()} MB
        </Card>
        <Card className="p-4">
          Disk: {health.disk_used_gb.toLocaleString()} GB / {health.disk_total_gb.toLocaleString()} GB
        </Card>
      </div>

      <Card className="p-5">
        <p className="text-sm font-semibold text-slate-200 mb-4">Service status</p>
        <div className="space-y-2">
          {health.services.map((s) => {
            const style = statusStyle(s.status)
            return (
              <div key={s.name} className="flex items-center justify-between py-2 border-b border-white/5 last:border-0">
                <div className="flex items-center gap-2.5">
                  <span className={`w-2 h-2 rounded-full ${style.dot} pulse-dot`} />
                  <span className="text-sm text-slate-300">{s.name}</span>
                  {s.detail && <span className="text-xs text-slate-500">— {s.detail}</span>}
                </div>
                <div className="flex items-center gap-4">
                  {s.latency_ms != null && <span className="text-xs text-slate-500">{Math.round(s.latency_ms)}ms</span>}
                  <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${style.badge}`}>
                    {s.status}
                  </span>
                </div>
              </div>
            )
          })}
        </div>
      </Card>
    </div>
  )
}
