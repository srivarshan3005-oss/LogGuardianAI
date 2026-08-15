import { useState, useEffect, useCallback } from 'react'
import { ScrollText, ShieldCheck, ShieldAlert as ShieldAlertIcon, RefreshCw } from 'lucide-react'
import Card from '../components/Card'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import EmptyState from '../components/EmptyState'
import { useToast } from '../hooks/useToast'
import * as auditService from '../services/auditService'
import { formatDateTime } from '../utils/formatters'

const PAGE_SIZE = 50

// Defensive redaction: the backend never writes secret material into
// AuditLog.details (verified across every writer — auth events carry only
// usernames/emails/ids, AI requests carry provider names and redaction
// counts, never keys or raw prompts), but this page renders arbitrary
// `details` JSON, so it still strips anything that even looks like a
// credential before it ever reaches the screen. Recursive so a secret-looking
// key nested inside an object or array (e.g. `details.request.api_key`) is
// masked too, not just top-level keys.
const SECRET_KEY_PATTERN = /key|token|secret|password|credential/i
const MASK = '••••••••'

function redactDetails(details) {
  if (Array.isArray(details)) {
    return details.map((value) => redactDetails(value))
  }
  if (!details || typeof details !== 'object') return details
  const out = {}
  for (const [key, value] of Object.entries(details)) {
    if (SECRET_KEY_PATTERN.test(key)) {
      out[key] = MASK
    } else if (value && typeof value === 'object') {
      out[key] = redactDetails(value)
    } else {
      out[key] = value
    }
  }
  return out
}

// Action names encode outcome by suffix (auth.login_success vs
// auth.login_failed, admin.* actions, workflow.* / workspace.* activity,
// ai.request) — used only to color the badge, not to hide anything.
function outcomeOf(action) {
  if (!action) return 'neutral'
  if (action.endsWith('_failed') || action.includes('denied') || action.includes('error')) return 'failure'
  if (action.endsWith('_success') || action.endsWith('_completed') || action.startsWith('admin.')) return 'success'
  return 'neutral'
}

function OutcomeBadge({ action }) {
  const outcome = outcomeOf(action)
  const styles = {
    success: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    failure: 'bg-red-500/15 text-red-300 border-red-500/30',
    neutral: 'bg-slate-500/15 text-slate-300 border-slate-500/30',
  }
  const Icon = outcome === 'failure' ? ShieldAlertIcon : ShieldCheck
  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-semibold border ${styles[outcome]}`}>
      <Icon size={11} aria-hidden="true" />
      {action}
    </span>
  )
}

function actorLabel(entry) {
  const username = entry.details && typeof entry.details === 'object' ? entry.details.username : null
  if (username) return username
  if (entry.actor_user_id) return entry.actor_user_id
  return 'System / unknown'
}

function resourceLabel(entry) {
  if (!entry.entity_type && !entry.entity_id) return '—'
  return [entry.entity_type, entry.entity_id].filter(Boolean).join(' · ')
}

export default function AuditLogPage() {
  const toast = useToast()

  const [action, setAction] = useState('ALL')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [page, setPage] = useState(1)

  const [entries, setEntries] = useState([])
  const [actions, setActions] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [hasMore, setHasMore] = useState(false)

  // Offset-based: each call fetches only ONE page's worth of rows (via
  // `offset`), and "load more" appends to what's already in memory instead
  // of re-requesting every previously-seen record with an ever-growing
  // `limit`. That old approach re-transferred and re-rendered the entire
  // history on every page, which got slower (and more expensive on the DB
  // side) the further an admin paged into the log.
  const load = useCallback(async (pageNum, { append = false } = {}) => {
    setLoading(true)
    setError(null)
    try {
      const data = await auditService.getAuditLog({
        action: action === 'ALL' ? undefined : action,
        startDate: startDate || undefined,
        endDate: endDate || undefined,
        limit: PAGE_SIZE,
        offset: (pageNum - 1) * PAGE_SIZE,
      })
      setEntries((prev) => (append ? [...prev, ...data] : data))
      setHasMore(data.length === PAGE_SIZE)
    } catch (err) {
      setError(err.message || 'Failed to load the audit log')
    } finally {
      setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [action, startDate, endDate])

  const loadActions = useCallback(async () => {
    try {
      const data = await auditService.getAuditLogActions()
      setActions(data)
    } catch (err) {
      // Non-fatal — the action filter dropdown just falls back to "All
      // actions" only. The main table load surfaces its own error state.
      toast.error(err.message || 'Failed to load audit action filters')
    }
  }, [toast])

  useEffect(() => {
    loadActions()
  }, [loadActions])

  useEffect(() => {
    setPage(1)
    load(1)
  }, [action, startDate, endDate, load])

  const loadMore = () => {
    const next = page + 1
    setPage(next)
    load(next, { append: true })
  }

  const refresh = () => {
    setPage(1)
    load(1)
  }

  return (
    <div className="space-y-5 slide-in">
      <div className="flex items-center gap-3">
        <div className="w-10 h-10 rounded-2xl bg-cyan-500/10 flex items-center justify-center">
          <ScrollText size={20} className="text-cyan-400" />
        </div>
        <div>
          <h1 className="text-lg font-bold text-white">Audit log</h1>
          <p className="text-xs text-slate-500">
            Security and admin events for your organization — logins, password changes, admin actions, and AI/workflow activity.
          </p>
        </div>
      </div>

      <Card className="p-4 grid grid-cols-1 md:grid-cols-4 gap-3">
        <select
          value={action}
          onChange={(e) => setAction(e.target.value)}
          aria-label="Filter by action"
          className="bg-white/5 border border-white/10 rounded-xl px-3 py-2 text-sm text-slate-200"
        >
          <option value="ALL">All actions</option>
          {actions.map((a) => <option key={a} value={a}>{a}</option>)}
        </select>
        <input
          type="date"
          value={startDate}
          onChange={(e) => setStartDate(e.target.value)}
          aria-label="From date"
          className="w-full bg-white/5 border border-white/10 rounded-xl px-3 py-2 text-sm text-slate-200"
        />
        <input
          type="date"
          value={endDate}
          onChange={(e) => setEndDate(e.target.value)}
          aria-label="To date"
          className="w-full bg-white/5 border border-white/10 rounded-xl px-3 py-2 text-sm text-slate-200"
        />
        <button
          onClick={refresh}
          disabled={loading}
          className="inline-flex items-center justify-center gap-2 px-3 py-2 rounded-xl border border-white/10 text-slate-300 text-sm font-medium hover:bg-white/5 disabled:opacity-50"
        >
          <RefreshCw size={14} className={loading ? 'animate-spin' : ''} /> Refresh
        </button>
      </Card>

      {error && <ErrorState message={error} onRetry={refresh} />}

      {!error && loading && entries.length === 0 && <LoadingState label="Loading audit log..." />}

      {!error && !loading && entries.length === 0 && (
        <EmptyState
          icon={ScrollText}
          title="No audit events found"
          description="Try widening your filters, or check back after some activity occurs."
        />
      )}

      {!error && entries.length > 0 && (
        <Card className="p-0 overflow-hidden">
          <div className="px-4 py-3 border-b border-white/10 flex items-center justify-between">
            <p className="text-xs font-semibold text-slate-400">{entries.length} events loaded</p>
          </div>
          <div className="max-h-[560px] overflow-y-auto">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-[#0B1220]">
                <tr className="text-left text-[11px] uppercase tracking-wider text-slate-500 border-b border-white/10">
                  <th className="px-4 py-2.5 font-semibold">Timestamp</th>
                  <th className="px-4 py-2.5 font-semibold">Action</th>
                  <th className="px-4 py-2.5 font-semibold">Actor</th>
                  <th className="px-4 py-2.5 font-semibold">Resource</th>
                  <th className="px-4 py-2.5 font-semibold">Details</th>
                </tr>
              </thead>
              <tbody>
                {entries.map((entry) => (
                  <tr key={entry.id} className="border-b border-white/5 hover:bg-white/[0.02] align-top">
                    <td className="px-4 py-2.5 text-xs text-slate-400 whitespace-nowrap">{formatDateTime(entry.created_at)}</td>
                    <td className="px-4 py-2.5"><OutcomeBadge action={entry.action} /></td>
                    <td className="px-4 py-2.5 text-xs text-slate-300">{actorLabel(entry)}</td>
                    <td className="px-4 py-2.5 text-xs text-slate-400">{resourceLabel(entry)}</td>
                    <td className="px-4 py-2.5 text-xs text-slate-500 mono max-w-xs truncate" title={JSON.stringify(redactDetails(entry.details))}>
                      {JSON.stringify(redactDetails(entry.details))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {hasMore && (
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
