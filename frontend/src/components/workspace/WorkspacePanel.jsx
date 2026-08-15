import { useState, useEffect, useCallback } from 'react'
import {
  Users, Activity as ActivityIcon, Bell, Sparkles, UserPlus, Trash2, HeartPulse,
  ShieldAlert, Bot, Boxes, Waypoints, Search, Loader2, GitBranch,
} from 'lucide-react'
import Card from '../Card'
import LoadingState from '../LoadingState'
import ErrorState from '../ErrorState'
import EmptyState from '../EmptyState'
import StatCard from '../StatCard'
import { RoleBadge } from '../../pages/WorkspacesPage'
import * as workspaceService from '../../services/workspaceService'
import { formatDateTime } from '../../utils/formatters'
import { useToast } from '../../hooks/useToast'
import { useAuth } from '../../hooks/useAuth'

const ROLE_OPTIONS = ['viewer', 'member', 'admin', 'owner']

const AI_KINDS = [
  { id: 'assistant', label: 'Repository Assistant', icon: Bot, needsQuestion: true },
  { id: 'multi_agent', label: 'Multi-Agent', icon: Boxes, needsQuestion: true },
  { id: 'health', label: 'Repository Health', icon: HeartPulse },
  { id: 'incident_prediction', label: 'Incident Prediction', icon: ShieldAlert },
  { id: 'context_graph', label: 'Context Graph', icon: Waypoints },
  { id: 'semantic_search', label: 'Semantic Search', icon: Search, needsQuery: true },
]

// --- Overview ----------------------------------------------------------------------

export function OverviewTab({ workspaceId }) {
  const [dashboard, setDashboard] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setDashboard(await workspaceService.getDashboard(workspaceId))
    } catch (err) {
      setError(err.message || 'Failed to load dashboard')
    } finally {
      setLoading(false)
    }
  }, [workspaceId])

  useEffect(() => { load() }, [load])

  if (loading) return <LoadingState label="Loading dashboard..." />
  if (error) return <ErrorState message={error} onRetry={load} />
  if (!dashboard) return null

  return (
    <div className="space-y-5">
      <div className="grid sm:grid-cols-4 gap-4">
        <StatCard label="Members" value={dashboard.members.length} icon={Users} />
        <StatCard label="Open discussions" value={dashboard.open_discussions.length} icon={ActivityIcon} />
        <StatCard label="Open reviews" value={dashboard.open_reviews.length} icon={GitBranch} />
        <StatCard label="Notifications" value={dashboard.notifications.length} icon={Bell} />
      </div>

      {dashboard.repository_health && (
        <Card className="p-5">
          <h3 className="text-sm font-semibold text-slate-200 mb-2 flex items-center gap-2">
            <HeartPulse size={15} className="text-emerald-400" /> Repository health
          </h3>
          <p className="text-xs text-slate-400">
            Quality score: <span className="text-slate-200 font-semibold">
              {dashboard.repository_health.quality_score ?? dashboard.repository_health.score ?? '—'}
            </span>
          </p>
        </Card>
      )}

      <div className="grid md:grid-cols-2 gap-4">
        <Card className="p-5">
          <h3 className="text-sm font-semibold text-slate-200 mb-3">Open discussions</h3>
          {dashboard.open_discussions.length === 0 ? (
            <p className="text-xs text-slate-500">No open discussions.</p>
          ) : (
            <ul className="space-y-2">
              {dashboard.open_discussions.map((d) => (
                <li key={d.id} className="text-xs text-slate-300 border-b border-white/5 pb-2 last:border-0">
                  {d.title}
                  <span className="block text-slate-600">{formatDateTime(d.updated_at)}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card className="p-5">
          <h3 className="text-sm font-semibold text-slate-200 mb-3">Open reviews</h3>
          {dashboard.open_reviews.length === 0 ? (
            <p className="text-xs text-slate-500">No open reviews.</p>
          ) : (
            <ul className="space-y-2">
              {dashboard.open_reviews.map((r) => (
                <li key={r.id} className="text-xs text-slate-300 border-b border-white/5 pb-2 last:border-0">
                  {r.title} <span className="text-slate-600">({r.base_ref} → {r.head_ref})</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Card className="p-5">
        <h3 className="text-sm font-semibold text-slate-200 mb-3">Recent activity</h3>
        {dashboard.recent_activity.length === 0 ? (
          <p className="text-xs text-slate-500">No activity yet.</p>
        ) : (
          <ul className="space-y-1.5">
            {dashboard.recent_activity.slice(0, 10).map((a) => (
              <li key={a.id} className="text-xs text-slate-400 flex justify-between gap-2">
                <span>{a.action.replace('workspace.', '').replaceAll('_', ' ')}</span>
                <span className="text-slate-600 shrink-0">{formatDateTime(a.created_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  )
}

// --- Members -------------------------------------------------------------------------

export function MembersTab({ workspaceId, myRole }) {
  const [members, setMembers] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [username, setUsername] = useState('')
  const [role, setRole] = useState('member')
  const [adding, setAdding] = useState(false)
  const toast = useToast()
  const { user } = useAuth()
  const canManage = myRole === 'owner' || myRole === 'admin'

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setMembers(await workspaceService.listMembers(workspaceId))
    } catch (err) {
      setError(err.message || 'Failed to load members')
    } finally {
      setLoading(false)
    }
  }, [workspaceId])

  useEffect(() => { load() }, [load])

  const handleAdd = async (e) => {
    e.preventDefault()
    if (!username.trim()) return
    setAdding(true)
    try {
      const m = await workspaceService.addMember(workspaceId, username.trim(), role)
      setMembers((prev) => [...prev, m])
      setUsername('')
      toast.success('Member added')
    } catch (err) {
      toast.error(err.message || 'Failed to add member')
    } finally {
      setAdding(false)
    }
  }

  const handleRoleChange = async (m, newRole) => {
    try {
      const updated = await workspaceService.updateMemberRole(workspaceId, m.user_id, newRole)
      setMembers((prev) => prev.map((x) => (x.id === m.id ? updated : x)))
    } catch (err) {
      toast.error(err.message || 'Failed to update role')
    }
  }

  const handleRemove = async (m) => {
    if (!window.confirm(`Remove ${m.username} from this workspace?`)) return
    try {
      await workspaceService.removeMember(workspaceId, m.user_id)
      setMembers((prev) => prev.filter((x) => x.id !== m.id))
    } catch (err) {
      toast.error(err.message || 'Failed to remove member')
    }
  }

  if (loading) return <LoadingState label="Loading members..." />
  if (error) return <ErrorState message={error} onRetry={load} />

  return (
    <div className="space-y-4">
      {canManage && (
        <Card className="p-4">
          <form onSubmit={handleAdd} className="flex flex-wrap items-center gap-2">
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="Username"
              aria-label="Username to add"
              className="bg-white/5 border border-white/10 rounded-lg px-3 py-1.5 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
            />
            <select
              value={role}
              onChange={(e) => setRole(e.target.value)}
              aria-label="Role for new member"
              className="bg-white/5 border border-white/10 rounded-lg px-2 py-1.5 text-xs text-slate-200 outline-none"
            >
              {ROLE_OPTIONS.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
            <button
              type="submit"
              disabled={adding || !username.trim()}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25 disabled:opacity-40"
            >
              {adding ? <Loader2 size={12} className="animate-spin" /> : <UserPlus size={12} />} Add member
            </button>
          </form>
        </Card>
      )}

      <Card className="p-0 overflow-hidden">
        <table className="w-full text-xs">
          <thead className="bg-white/5 text-slate-500 uppercase text-[10px]">
            <tr>
              <th className="text-left px-4 py-2">User</th>
              <th className="text-left px-4 py-2">Role</th>
              <th className="text-left px-4 py-2">Joined</th>
              {canManage && <th className="px-4 py-2" />}
            </tr>
          </thead>
          <tbody>
            {members.map((m) => (
              <tr key={m.id} className="border-t border-white/5">
                <td className="px-4 py-2.5 text-slate-200">
                  {m.username} {m.user_id === user?.id && <span className="text-slate-600">(you)</span>}
                </td>
                <td className="px-4 py-2.5">
                  {canManage ? (
                    <select
                      value={m.role}
                      onChange={(e) => handleRoleChange(m, e.target.value)}
                      aria-label={`Role for ${m.username}`}
                      className="bg-white/5 border border-white/10 rounded-lg px-2 py-1 text-[11px] text-slate-200 outline-none"
                    >
                      {ROLE_OPTIONS.map((r) => <option key={r} value={r}>{r}</option>)}
                    </select>
                  ) : (
                    <RoleBadge role={m.role} />
                  )}
                </td>
                <td className="px-4 py-2.5 text-slate-500">{formatDateTime(m.joined_at)}</td>
                {canManage && (
                  <td className="px-4 py-2.5 text-right">
                    <button
                      onClick={() => handleRemove(m)}
                      aria-label={`Remove ${m.username}`}
                      className="p-1.5 rounded-lg text-slate-500 hover:text-red-400 hover:bg-red-500/10"
                    >
                      <Trash2 size={13} />
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  )
}

// --- Activity --------------------------------------------------------------------

export function ActivityTab({ workspaceId }) {
  const [items, setItems] = useState(null)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      setItems(await workspaceService.getActivity(workspaceId, 100))
    } catch (err) {
      setError(err.message || 'Failed to load activity')
    }
  }, [workspaceId])

  useEffect(() => { load() }, [load])

  if (error) return <ErrorState message={error} onRetry={load} />
  if (items === null) return <LoadingState label="Loading activity..." />
  if (items.length === 0) return <EmptyState icon={ActivityIcon} title="No activity yet" />

  return (
    <Card className="p-5">
      <ul className="space-y-2">
        {items.map((a) => (
          <li key={a.id} className="flex items-center justify-between text-xs border-b border-white/5 pb-2 last:border-0">
            <span className="text-slate-300">{a.action.replace('workspace.', '').replaceAll('_', ' ')}</span>
            <span className="text-slate-600">{formatDateTime(a.created_at)}</span>
          </li>
        ))}
      </ul>
    </Card>
  )
}

// --- Notifications -----------------------------------------------------------------

export function NotificationsTab({ workspaceId }) {
  const [items, setItems] = useState(null)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      setItems(await workspaceService.getNotifications(workspaceId, 100))
    } catch (err) {
      setError(err.message || 'Failed to load notifications')
    }
  }, [workspaceId])

  useEffect(() => { load() }, [load])

  if (error) return <ErrorState message={error} onRetry={load} />
  if (items === null) return <LoadingState label="Loading notifications..." />
  if (items.length === 0) return <EmptyState icon={Bell} title="No notifications" description="You're all caught up." />

  return (
    <Card className="p-5">
      <ul className="space-y-2">
        {items.map((n) => (
          <li key={n.id} className="flex items-center justify-between text-xs border-b border-white/5 pb-2 last:border-0">
            <span className="text-slate-300">{n.action.replace('workspace.', '').replaceAll('_', ' ')}</span>
            <span className="text-slate-600">{formatDateTime(n.created_at)}</span>
          </li>
        ))}
      </ul>
    </Card>
  )
}

// --- Shared AI analysis --------------------------------------------------------------

export function AIAnalysisTab({ workspaceId, hasRepository }) {
  const [kind, setKind] = useState('health')
  const [question, setQuestion] = useState('')
  const [query, setQuery] = useState('')
  const [running, setRunning] = useState(false)
  const [result, setResult] = useState(null)
  const toast = useToast()

  const selected = AI_KINDS.find((k) => k.id === kind)

  const run = async (e) => {
    e.preventDefault()
    setRunning(true)
    setResult(null)
    try {
      const payload = { kind }
      if (selected?.needsQuestion) payload.question = question
      if (selected?.needsQuery) payload.query = query
      const res = await workspaceService.requestAIAnalysis(workspaceId, payload)
      setResult(res)
      toast.success('Analysis complete')
    } catch (err) {
      toast.error(err.message || 'Analysis failed')
    } finally {
      setRunning(false)
    }
  }

  if (!hasRepository) {
    return <EmptyState icon={Sparkles} title="No repository linked" description="Link a repository to this workspace to request AI analysis." />
  }

  return (
    <div className="space-y-4">
      <Card className="p-5">
        <form onSubmit={run} className="space-y-3">
          <div className="flex flex-wrap gap-2">
            {AI_KINDS.map((k) => {
              const Icon = k.icon
              return (
                <button
                  key={k.id}
                  type="button"
                  onClick={() => setKind(k.id)}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border ${
                    kind === k.id
                      ? 'bg-cyan-500/15 border-cyan-500/30 text-cyan-300'
                      : 'border-white/10 text-slate-400 hover:bg-white/5'
                  }`}
                >
                  <Icon size={13} /> {k.label}
                </button>
              )
            })}
          </div>
          {selected?.needsQuestion && (
            <input
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask a question about the repository..."
              aria-label="AI question"
              className="w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
            />
          )}
          {selected?.needsQuery && (
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Semantic search query..."
              aria-label="Semantic search query"
              className="w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
            />
          )}
          <button
            type="submit"
            disabled={running || (selected?.needsQuestion && !question.trim()) || (selected?.needsQuery && !query.trim())}
            className="flex items-center gap-2 px-4 py-2 rounded-xl bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-sm font-medium hover:bg-cyan-500/25 disabled:opacity-40"
          >
            {running ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />} Run analysis
          </button>
        </form>
      </Card>

      {result && (
        <Card className="p-5">
          <h3 className="text-sm font-semibold text-slate-200 mb-2">Result — {result.kind}</h3>
          <pre className="text-[11px] text-slate-400 bg-black/30 rounded-lg p-3 overflow-auto max-h-96 whitespace-pre-wrap">
            {JSON.stringify(result.result, null, 2)}
          </pre>
        </Card>
      )}
    </div>
  )
}

