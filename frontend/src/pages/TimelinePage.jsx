import { useState, useEffect, useCallback } from 'react'
import { GitBranch } from 'lucide-react'
import Card from '../components/Card'
import Badge from '../components/Badge'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import EmptyState from '../components/EmptyState'
import * as incidentService from '../services/incidentService'
import { LEVEL_COLORS } from '../utils/constants'
import { formatTime } from '../utils/formatters'

export default function TimelinePage() {
  const [incidents, setIncidents] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [selectedId, setSelectedId] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await incidentService.listIncidents()
      setIncidents(data)
      if (data.length) setSelectedId((prev) => prev || data[0].id)
    } catch (err) {
      setError(err.message || 'Failed to load incidents')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const active = incidents.find((i) => i.id === selectedId)

  if (loading) return <LoadingState label="Loading incident timeline..." />
  if (error) return <ErrorState message={error} onRetry={load} />
  if (!incidents.length) {
    return (
      <EmptyState icon={GitBranch} title="No incident chain to display" description="Upload logs to visualize the incident timeline." />
    )
  }

  const chain = active
    ? [
        { label: 'Application started', level: 'INFO' },
        { label: 'Warning threshold crossed', level: 'WARNING' },
        { label: `${active.module} degraded`, level: 'ERROR' },
        { label: active.title, level: active.severity },
        { label: active.severity === 'FATAL' ? 'Service crash' : 'Incident escalated', level: active.severity },
      ]
    : []

  return (
    <div className="grid grid-cols-1 lg:grid-cols-4 gap-6 slide-in">
      <Card className="p-4 lg:col-span-1 h-fit">
        <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-3">Incidents</p>
        <div className="space-y-2">
          {incidents.map((inc) => (
            <button
              key={inc.id}
              onClick={() => setSelectedId(inc.id)}
              className={`w-full text-left p-2.5 rounded-lg text-xs border ${selectedId === inc.id ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 text-slate-400 hover:bg-white/5'}`}
            >
              {inc.id} · {inc.service}
            </button>
          ))}
        </div>
      </Card>

      <Card className="p-8 lg:col-span-3">
        <div className="flex items-center justify-between mb-6">
          <h3 className="text-sm font-semibold text-slate-200">Incident chain — {active?.id}</h3>
          <span className="text-xs text-slate-500">
            {active && formatTime(active.first_seen)} → {active && formatTime(active.last_seen)}
          </span>
        </div>
        <div className="relative pl-8">
          <div className="absolute left-[15px] top-2 bottom-2 w-0.5 bg-gradient-to-b from-cyan-500/60 via-amber-500/60 to-red-500/60" />
          {chain.map((step, i) => (
            <div key={i} className="relative mb-8 last:mb-0 slide-in" style={{ animationDelay: `${i * 100}ms` }}>
              <div className="absolute -left-8 w-4 h-4 rounded-full border-2 border-[#0F172A]" style={{ background: LEVEL_COLORS[step.level] }} />
              <div className="flex items-center gap-2 mb-1">
                <Badge level={step.level} />
                <span className="text-[11px] text-slate-500">Step {i + 1}</span>
              </div>
              <p className="text-sm font-medium text-slate-200">{step.label}</p>
            </div>
          ))}
        </div>
      </Card>
    </div>
  )
}
