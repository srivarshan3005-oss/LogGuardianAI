import { useState, useEffect, useCallback, useMemo, Fragment } from 'react'
import Card from '../components/Card'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import * as logsService from '../services/logsService'
import { SERVICES, SERVICE_CATEGORY, CATEGORIES } from '../utils/constants'

const SEVERE = ['ERROR', 'CRITICAL', 'FATAL']

export default function HeatmapPage() {
  const [mode, setMode] = useState('service')
  const [logs, setLogs] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      // Pull a large recent window of logs to aggregate client-side.
      const data = await logsService.searchLogs({ limit: 1000 })
      setLogs(data.filter((l) => SEVERE.includes(l.level)))
    } catch (err) {
      setError(err.message || 'Failed to load logs')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const rowKeys = mode === 'service' ? SERVICES : CATEGORIES

  const grid = useMemo(() => {
    const map = {}
    rowKeys.forEach((k) => { map[k] = Array(24).fill(0) })
    logs.forEach((l) => {
      const h = new Date(l.timestamp).getHours()
      const key = mode === 'service' ? l.service : SERVICE_CATEGORY[l.service]
      if (map[key]) map[key][h]++
    })
    return map
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [logs, mode])

  const max = Math.max(1, ...Object.values(grid).flat())

  const colorFor = (v) => {
    if (v === 0) return 'rgba(148,163,184,0.06)'
    const intensity = v / max
    const r = Math.round(30 + intensity * 220)
    const g = Math.round(64 - intensity * 40)
    const b = Math.round(80 - intensity * 60)
    return `rgba(${r},${g},${b},${0.35 + intensity * 0.55})`
  }

  if (loading) return <LoadingState label="Aggregating heat map..." />
  if (error) return <ErrorState message={error} onRetry={load} />

  return (
    <Card className="p-6 slide-in overflow-x-auto">
      <div className="flex flex-wrap items-center justify-between gap-y-2 mb-5">
        <h2 className="text-sm font-semibold text-slate-200">
          {mode === 'service' ? 'Service failure heat map' : 'Category failure heat map'}
        </h2>
        <div className="flex items-center gap-3">
          <span className="text-xs text-slate-500">Errors by hour of day</span>
          <div className="flex gap-1.5">
            <button
              onClick={() => setMode('service')}
              className={`px-2.5 py-1 rounded-lg text-[11px] border ${mode === 'service' ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 text-slate-400'}`}
            >
              By service
            </button>
            <button
              onClick={() => setMode('category')}
              className={`px-2.5 py-1 rounded-lg text-[11px] border ${mode === 'category' ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 text-slate-400'}`}
            >
              By category
            </button>
          </div>
        </div>
      </div>
      <div className="min-w-[760px]">
        <div className="grid gap-1" style={{ gridTemplateColumns: '140px repeat(24, 1fr)' }}>
          <div />
          {Array.from({ length: 24 }).map((_, h) => (
            <div key={h} className="text-[9px] text-slate-500 text-center">{h}</div>
          ))}
          {rowKeys.map((rowKey) => (
            <Fragment key={rowKey}>
              <div className="text-xs text-slate-400 flex items-center pr-2 truncate">{rowKey}</div>
              {grid[rowKey].map((v, h) => (
                <div
                  key={`${rowKey}-${h}`}
                  title={`${rowKey} · ${h}:00 · ${v} errors`}
                  className="aspect-square rounded-[4px] hover:ring-2 hover:ring-cyan-400 transition-all"
                  style={{ background: colorFor(v) }}
                />
              ))}
            </Fragment>
          ))}
        </div>
      </div>
      <div className="flex items-center gap-2 mt-5 text-xs text-slate-500">
        Less
        {[0, 0.25, 0.5, 0.75, 1].map((v) => (
          <div key={v} className="w-4 h-4 rounded" style={{ background: colorFor(v * max) }} />
        ))}
        More
      </div>
    </Card>
  )
}
