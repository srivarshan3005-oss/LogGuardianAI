import { useState, useEffect, useCallback } from 'react'
import { Search } from 'lucide-react'
import Card from '../components/Card'
import Badge from '../components/Badge'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import * as logsService from '../services/logsService'
import { SERVICES } from '../utils/constants'
import { formatDateTime } from '../utils/formatters'

const PAGE_SIZE = 50

export default function AdvancedSearchPage() {
  const [query, setQuery] = useState('')
  const [level, setLevel] = useState('ALL')
  const [service, setService] = useState('ALL')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [page, setPage] = useState(1)
  const [results, setResults] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const runSearch = useCallback(async (pageNum) => {
    setLoading(true)
    setError(null)
    try {
      const data = await logsService.searchLogs({
        query, level, service, dateFrom, dateTo, limit: pageNum * PAGE_SIZE,
      })
      setResults(data)
    } catch (err) {
      setError(err.message || 'Search failed')
    } finally {
      setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, level, service, dateFrom, dateTo])

  useEffect(() => {
    setPage(1)
    runSearch(1)
  }, [query, level, service, dateFrom, dateTo, runSearch])

  const loadMore = () => {
    const next = page + 1
    setPage(next)
    runSearch(next)
  }

  return (
    <div className="space-y-5 slide-in">
      <Card className="p-4 grid grid-cols-1 md:grid-cols-5 gap-3">
        <div className="md:col-span-2 relative">
          <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" aria-hidden="true" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Search log keyword"
            placeholder="Search keyword, message, module..."
            className="w-full bg-white/5 border border-white/10 rounded-xl pl-9 pr-3 py-2 text-sm text-slate-200 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-cyan-500/40"
          />
        </div>
        <select value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Filter by severity" className="bg-white/5 border border-white/10 rounded-xl px-3 py-2 text-sm text-slate-200">
          <option value="ALL">All severities</option>
          {['FATAL', 'CRITICAL', 'ERROR', 'WARNING', 'INFO'].map((l) => <option key={l} value={l}>{l}</option>)}
        </select>
        <select value={service} onChange={(e) => setService(e.target.value)} aria-label="Filter by service" className="bg-white/5 border border-white/10 rounded-xl px-3 py-2 text-sm text-slate-200">
          <option value="ALL">All services</option>
          {SERVICES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <div className="flex gap-2">
          <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} aria-label="From date" className="w-full bg-white/5 border border-white/10 rounded-xl px-2 py-2 text-xs text-slate-200" />
          <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} aria-label="To date" className="w-full bg-white/5 border border-white/10 rounded-xl px-2 py-2 text-xs text-slate-200" />
        </div>
      </Card>

      {error && <ErrorState message={error} onRetry={() => runSearch(page)} />}

      {!error && (
        <Card className="p-0 overflow-hidden">
          <div className="px-4 py-3 border-b border-white/10 flex items-center justify-between">
            <p className="text-xs font-semibold text-slate-400">{results.length} results loaded</p>
          </div>
          <div className="max-h-[520px] overflow-y-auto">
            {loading && results.length === 0 && <LoadingState label="Searching..." />}
            {!loading && results.length === 0 && (
              <p className="text-sm text-slate-500 text-center py-10">No log entries match your filters.</p>
            )}
            {results.map((l) => (
              <div key={l.id} className="px-4 py-2.5 border-b border-white/5 flex items-start gap-3 hover:bg-white/[0.02]">
                <Badge level={l.level} />
                <div className="min-w-0 flex-1">
                  <p className="text-xs text-slate-300 mono truncate">{l.message}</p>
                  <p className="text-[10px] text-slate-500 mt-0.5">
                    {l.service} · {l.module} · {formatDateTime(l.timestamp)}
                  </p>
                </div>
              </div>
            ))}
          </div>
          {results.length >= page * PAGE_SIZE && (
            <div className="p-3 border-t border-white/10 text-center">
              <button
                onClick={loadMore}
                disabled={loading}
                className="text-xs px-4 py-2 rounded-lg border border-white/10 text-slate-300 hover:bg-white/5 disabled:opacity-50"
              >
                {loading ? 'Loading...' : 'Load more'}
              </button>
            </div>
          )}
        </Card>
      )}
    </div>
  )
}
