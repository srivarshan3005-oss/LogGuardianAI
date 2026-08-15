import { useState, useEffect, useCallback } from 'react'
import {
  Server, Plus, Trash2, PlayCircle, ToggleLeft, ToggleRight, RefreshCw,
  Container, Boxes as K8sIcon, GitMerge, Activity, Clock, AlertTriangle,
} from 'lucide-react'
import Card from '../components/Card'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import EmptyState from '../components/EmptyState'
import * as infra from '../services/infrastructureService'
import { formatDateTime } from '../utils/formatters'
import { useToast } from '../hooks/useToast'
import { useAuth } from '../hooks/useAuth'

const TABS = ['Overview', 'Docker', 'Kubernetes', 'CI/CD', 'Events', 'Timeline', 'Connections']

const CONNECTION_TYPES = ['docker', 'kubernetes', 'github_actions', 'gitlab_ci', 'jenkins']

const STATUS_STYLE = {
  connected: 'text-emerald-300 bg-emerald-500/10 border-emerald-500/20',
  unavailable: 'text-slate-400 bg-slate-500/10 border-slate-500/20',
  invalid: 'text-red-300 bg-red-500/10 border-red-500/20',
  disabled: 'text-amber-300 bg-amber-500/10 border-amber-500/20',
  degraded: 'text-amber-300 bg-amber-500/10 border-amber-500/20',
}

const SEVERITY_STYLE = {
  info: 'text-cyan-300 bg-cyan-500/10 border-cyan-500/20',
  warning: 'text-amber-300 bg-amber-500/10 border-amber-500/20',
  critical: 'text-red-300 bg-red-500/10 border-red-500/20',
}

function StatusPill({ status }) {
  return (
    <span className={`inline-flex items-center px-2.5 py-1 rounded-full text-[11px] font-semibold border ${STATUS_STYLE[status] || STATUS_STYLE.unavailable}`}>
      {status || 'unknown'}
    </span>
  )
}

function SeverityPill({ severity }) {
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold border ${SEVERITY_STYLE[severity] || SEVERITY_STYLE.info}`}>
      {severity}
    </span>
  )
}

export default function InfrastructurePage() {
  const [tab, setTab] = useState('Overview')
  const toast = useToast()
  const { role } = useAuth()
  const isAdmin = role === 'admin'

  return (
    <div className="max-w-6xl mx-auto px-4 py-8 space-y-6">
      <div className="flex items-center gap-3">
        <Server className="text-cyan-400" size={26} />
        <div>
          <h1 className="text-xl font-bold text-slate-100">Infrastructure Intelligence</h1>
          <p className="text-sm text-slate-500">Docker, Kubernetes, and CI/CD health, deployment history, and risk correlation.</p>
        </div>
      </div>

      <div className="flex gap-1 flex-wrap border-b border-white/10 pb-2">
        {TABS.map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`px-3 py-1.5 rounded-lg text-sm font-medium transition ${
              tab === t ? 'bg-cyan-500/15 text-cyan-300' : 'text-slate-400 hover:bg-white/5'
            }`}
          >
            {t}
          </button>
        ))}
      </div>

      {tab === 'Overview' && <OverviewTab />}
      {tab === 'Docker' && <DockerTab />}
      {tab === 'Kubernetes' && <KubernetesTab />}
      {tab === 'CI/CD' && <CicdTab />}
      {tab === 'Events' && <EventsTab />}
      {tab === 'Timeline' && <TimelineTab toast={toast} />}
      {tab === 'Connections' && <ConnectionsTab toast={toast} isAdmin={isAdmin} />}
    </div>
  )
}

// --- Overview -------------------------------------------------------------

function OverviewTab() {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setData(await infra.getOverview())
    } catch (err) {
      setError(err.message || 'Failed to load infrastructure overview')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  if (loading) return <LoadingState label="Loading infrastructure overview..." />
  if (error) return <ErrorState message={error} onRetry={load} />
  if (!data) return null

  return (
    <div className="space-y-6">
      <div className="flex justify-end">
        <RefreshButton onClick={load} />
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <StatCard label="Connected sources" value={data.connected_sources} accent="text-emerald-300" />
        <StatCard label="Unavailable sources" value={data.unavailable_sources} accent="text-slate-300" />
        <StatCard label="Total connections" value={data.total_connections} accent="text-cyan-300" />
        <StatCard label="Active incidents" value={data.active_incidents} accent="text-red-300" />
      </div>

      {data.total_connections === 0 && (
        <EmptyState icon={Server} title="No infrastructure connections yet"
          description="Add a Docker, Kubernetes, or CI/CD connection under the Connections tab to see live status here." />
      )}

      <div className="grid md:grid-cols-3 gap-4">
        <SourceSummaryCard icon={Container} label="Docker" summary={data.docker} />
        <SourceSummaryCard icon={K8sIcon} label="Kubernetes" summary={data.kubernetes} />
        <SourceSummaryCard icon={GitMerge} label="CI/CD" summary={data.cicd} />
      </div>

      <Card className="p-5">
        <h3 className="text-sm font-semibold text-slate-200 mb-3">Recent failures</h3>
        {data.recent_failures.length === 0 ? (
          <p className="text-sm text-slate-500">No recent critical infrastructure events.</p>
        ) : (
          <EventList events={data.recent_failures} />
        )}
      </Card>
    </div>
  )
}

function StatCard({ label, value, accent }) {
  return (
    <Card className="p-4">
      <p className="text-xs text-slate-500 uppercase tracking-wide">{label}</p>
      <p className={`text-2xl font-bold mt-1 ${accent}`}>{value ?? 0}</p>
    </Card>
  )
}

function SourceSummaryCard({ icon: Icon, label, summary }) {
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between mb-2">
        <div className="flex items-center gap-2">
          <Icon size={18} className="text-cyan-400" />
          <span className="text-sm font-semibold text-slate-200">{label}</span>
        </div>
        <StatusPill status={summary?.status} />
      </div>
      {summary?.status === 'unavailable' && (summary?.connections?.length ?? 0) === 0 ? (
        <p className="text-xs text-slate-500">No {label} connections configured.</p>
      ) : (
        <p className="text-xs text-slate-500">
          {(summary?.connections || []).length} connection(s) · {(summary?.risks || []).length} risk(s)
        </p>
      )}
    </Card>
  )
}

function RefreshButton({ onClick }) {
  return (
    <button onClick={onClick}
      className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border border-white/15 text-slate-300 text-xs font-medium hover:bg-white/5">
      <RefreshCw size={13} /> Refresh
    </button>
  )
}

function EventList({ events }) {
  return (
    <div className="space-y-2">
      {events.map((e) => (
        <div key={e.id} className="flex items-center justify-between gap-3 text-sm border-b border-white/5 pb-2 last:border-0">
          <div className="min-w-0">
            <p className="text-slate-200 truncate">{e.message || `${e.source} · ${e.event_type}`}</p>
            <p className="text-xs text-slate-500">{e.source} · {e.resource || e.service || '—'} · {formatDateTime(e.occurred_at)}</p>
          </div>
          <SeverityPill severity={e.severity} />
        </div>
      ))}
    </div>
  )
}

// --- Docker -------------------------------------------------------------

function DockerTab() {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setData(await infra.getDockerHealth())
    } catch (err) {
      setError(err.message || 'Failed to load Docker health')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  if (loading) return <LoadingState label="Loading Docker health..." />
  if (error) return <ErrorState message={error} onRetry={load} />
  if (!data) return null

  if (!data.connections || data.connections.length === 0) {
    return <EmptyState icon={Container} title="No Docker connections" description="Add a Docker connection under the Connections tab." />
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <StatusPill status={data.status} />
        <RefreshButton onClick={load} />
      </div>
      {data.risks?.length > 0 && <RiskList risks={data.risks} />}
      <Card className="p-5 overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-slate-500 uppercase">
              <th className="pb-2">Container</th><th className="pb-2">Status</th><th className="pb-2">Health</th>
              <th className="pb-2">Restarts</th><th className="pb-2">CPU%</th><th className="pb-2">Mem%</th>
            </tr>
          </thead>
          <tbody>
            {(data.containers || []).map((c) => (
              <tr key={c.id} className="border-t border-white/5">
                <td className="py-2 text-slate-200">{c.name}</td>
                <td className="py-2 text-slate-400">{c.status}</td>
                <td className="py-2 text-slate-400">{c.health || '—'}</td>
                <td className={`py-2 ${c.restart_count >= 5 ? 'text-red-300' : 'text-slate-400'}`}>{c.restart_count}</td>
                <td className="py-2 text-slate-400">{c.cpu_percent != null ? c.cpu_percent.toFixed(1) : '—'}</td>
                <td className="py-2 text-slate-400">{c.memory_percent != null ? c.memory_percent.toFixed(1) : '—'}</td>
              </tr>
            ))}
            {(data.containers || []).length === 0 && (
              <tr><td colSpan={6} className="py-4 text-center text-slate-500">No containers reported (source connected but empty).</td></tr>
            )}
          </tbody>
        </table>
      </Card>
    </div>
  )
}

function RiskList({ risks }) {
  return (
    <Card className="p-4">
      <div className="space-y-2">
        {risks.map((r, i) => (
          <div key={i} className="flex items-center gap-2 text-sm">
            <AlertTriangle size={14} className={r.severity === 'critical' ? 'text-red-400' : 'text-amber-400'} />
            <span className="text-slate-300">{r.detail}</span>
          </div>
        ))}
      </div>
    </Card>
  )
}

// --- Kubernetes -------------------------------------------------------------

function KubernetesTab() {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setData(await infra.getKubernetesHealth())
    } catch (err) {
      setError(err.message || 'Failed to load Kubernetes health')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  if (loading) return <LoadingState label="Loading Kubernetes health..." />
  if (error) return <ErrorState message={error} onRetry={load} />
  if (!data) return null

  if (!data.connections || data.connections.length === 0) {
    return <EmptyState icon={K8sIcon} title="No Kubernetes connections" description="Add a Kubernetes connection under the Connections tab." />
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <StatusPill status={data.status} />
        <RefreshButton onClick={load} />
      </div>
      {data.risks?.length > 0 && <RiskList risks={data.risks} />}
      <Card className="p-5 overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-slate-500 uppercase">
              <th className="pb-2">Pod</th><th className="pb-2">Namespace</th><th className="pb-2">Phase</th>
              <th className="pb-2">Ready</th><th className="pb-2">Restarts</th>
            </tr>
          </thead>
          <tbody>
            {(data.pods || []).map((p) => (
              <tr key={`${p.namespace}/${p.name}`} className="border-t border-white/5">
                <td className="py-2 text-slate-200">{p.name}</td>
                <td className="py-2 text-slate-400">{p.namespace}</td>
                <td className="py-2 text-slate-400">{p.phase}</td>
                <td className="py-2 text-slate-400">{p.ready ? 'yes' : 'no'}</td>
                <td className={`py-2 ${p.restart_count >= 5 ? 'text-red-300' : 'text-slate-400'}`}>{p.restart_count}</td>
              </tr>
            ))}
            {(data.pods || []).length === 0 && (
              <tr><td colSpan={5} className="py-4 text-center text-slate-500">No pods reported (source connected but empty).</td></tr>
            )}
          </tbody>
        </table>
      </Card>
    </div>
  )
}

// --- CI/CD -------------------------------------------------------------

function CicdTab() {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setData(await infra.getCicdHealth())
    } catch (err) {
      setError(err.message || 'Failed to load CI/CD health')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  if (loading) return <LoadingState label="Loading CI/CD health..." />
  if (error) return <ErrorState message={error} onRetry={load} />
  if (!data) return null

  if (!data.connections || data.connections.length === 0) {
    return <EmptyState icon={GitMerge} title="No CI/CD connections" description="Add a GitHub Actions, GitLab CI, or Jenkins connection under the Connections tab." />
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <StatusPill status={data.status} />
        <RefreshButton onClick={load} />
      </div>
      <Card className="p-5 overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-slate-500 uppercase">
              <th className="pb-2">Run/Build</th><th className="pb-2">Status</th><th className="pb-2">Branch</th><th className="pb-2">Commit</th>
            </tr>
          </thead>
          <tbody>
            {(data.runs || []).map((r, i) => (
              <tr key={r.id || `${r.job}-${r.build_number}` || i} className="border-t border-white/5">
                <td className="py-2 text-slate-200">{r.name || r.job || r.id}</td>
                <td className="py-2 text-slate-400">{r.conclusion || r.status}</td>
                <td className="py-2 text-slate-400">{r.branch || '—'}</td>
                <td className="py-2 text-slate-400 font-mono text-xs">{(r.commit_sha || '').slice(0, 10) || '—'}</td>
              </tr>
            ))}
            {(data.runs || []).length === 0 && (
              <tr><td colSpan={4} className="py-4 text-center text-slate-500">No runs reported (source connected but empty).</td></tr>
            )}
          </tbody>
        </table>
      </Card>
    </div>
  )
}

// --- Events -------------------------------------------------------------

function EventsTab() {
  const [items, setItems] = useState([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [severity, setSeverity] = useState('')
  const [source, setSource] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const params = { limit: 50 }
      if (severity) params.severity = severity
      if (source) params.source = source
      const data = await infra.listEvents(params)
      setItems(data.items)
      setTotal(data.total)
    } catch (err) {
      setError(err.message || 'Failed to load infrastructure events')
    } finally {
      setLoading(false)
    }
  }, [severity, source])

  useEffect(() => { load() }, [load])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2 items-center justify-between">
        <div className="flex gap-2">
          <select value={severity} onChange={(e) => setSeverity(e.target.value)}
            className="bg-white/5 border border-white/10 rounded-lg px-2 py-1.5 text-sm text-slate-300">
            <option value="">All severities</option>
            <option value="info">Info</option>
            <option value="warning">Warning</option>
            <option value="critical">Critical</option>
          </select>
          <select value={source} onChange={(e) => setSource(e.target.value)}
            className="bg-white/5 border border-white/10 rounded-lg px-2 py-1.5 text-sm text-slate-300">
            <option value="">All sources</option>
            <option value="docker">Docker</option>
            <option value="kubernetes">Kubernetes</option>
            <option value="github_actions">GitHub Actions</option>
            <option value="gitlab_ci">GitLab CI</option>
            <option value="jenkins">Jenkins</option>
          </select>
        </div>
        <RefreshButton onClick={load} />
      </div>

      {loading && <LoadingState label="Loading events..." />}
      {!loading && error && <ErrorState message={error} onRetry={load} />}
      {!loading && !error && items.length === 0 && (
        <EmptyState icon={Activity} title="No infrastructure events" description="Events appear here as they're collected from connected sources." />
      )}
      {!loading && !error && items.length > 0 && (
        <Card className="p-5">
          <p className="text-xs text-slate-500 mb-3">{total} total event(s)</p>
          <EventList events={items} />
        </Card>
      )}
    </div>
  )
}

// --- Timeline -------------------------------------------------------------

function TimelineTab({ toast }) {
  const [timeline, setTimeline] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [correlation, setCorrelation] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setTimeline(await infra.getDeploymentTimeline())
    } catch (err) {
      setError(err.message || 'Failed to load deployment timeline')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const viewCorrelation = async (eventId) => {
    try {
      setCorrelation(await infra.getDeploymentCorrelation(eventId))
    } catch (err) {
      toast.error(err.message || 'Failed to load correlation')
    }
  }

  if (loading) return <LoadingState label="Loading deployment timeline..." />
  if (error) return <ErrorState message={error} onRetry={load} />

  if (timeline.length === 0) {
    return <EmptyState icon={Clock} title="No deployments recorded" description="Deployment events from CI/CD collection will appear here as a timeline." />
  }

  return (
    <div className="grid md:grid-cols-2 gap-6">
      <div className="space-y-3">
        {timeline.map((dep) => (
          <Card key={dep.id} className="p-4 cursor-pointer hover:bg-white/[0.06]" onClick={() => viewCorrelation(dep.id)}>
            <div className="flex justify-between items-start">
              <div>
                <p className="text-sm font-semibold text-slate-200">{dep.message || dep.id}</p>
                <p className="text-xs text-slate-500">{dep.source} · {formatDateTime(dep.occurred_at)}</p>
              </div>
              <SeverityPill severity={dep.severity} />
            </div>
            {dep.correlated_events?.length > 0 && (
              <p className="text-xs text-amber-300 mt-2">{dep.correlated_events.length} related infrastructure event(s)</p>
            )}
          </Card>
        ))}
      </div>
      <div>
        {!correlation ? (
          <Card className="p-6 text-center text-sm text-slate-500">Select a deployment to see correlated evidence.</Card>
        ) : (
          <Card className="p-5 space-y-3">
            <h3 className="text-sm font-semibold text-slate-200">Correlation evidence</h3>
            {correlation.evidence.length === 0 ? (
              <p className="text-sm text-slate-500">No supporting evidence found linking this deployment to further incidents.</p>
            ) : (
              <ul className="space-y-1 list-disc list-inside text-sm text-slate-300">
                {correlation.evidence.map((e, i) => <li key={i}>{e}</li>)}
              </ul>
            )}
            {correlation.risky_modules?.length > 0 && (
              <div>
                <p className="text-xs text-slate-500 uppercase mt-3 mb-1">Risky modules</p>
                {correlation.risky_modules.map((m, i) => (
                  <p key={i} className="text-xs text-slate-400 font-mono">{m.path}</p>
                ))}
              </div>
            )}
          </Card>
        )}
      </div>
    </div>
  )
}

// --- Connections -------------------------------------------------------------

function ConnectionsTab({ toast, isAdmin }) {
  const [connections, setConnections] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [creating, setCreating] = useState(false)
  const [form, setForm] = useState({ name: '', connection_type: 'docker', configJson: '{}', secret: '' })
  const [testingId, setTestingId] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setConnections(await infra.listConnections())
    } catch (err) {
      setError(err.message || 'Failed to load connections')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const handleCreate = async (e) => {
    e.preventDefault()
    if (!form.name.trim()) return
    let config
    try {
      config = form.configJson.trim() ? JSON.parse(form.configJson) : {}
    } catch {
      toast.error('Config must be valid JSON')
      return
    }
    setCreating(true)
    try {
      const conn = await infra.createConnection({
        name: form.name.trim(), connection_type: form.connection_type,
        config, secret: form.secret || undefined,
      })
      setConnections((prev) => [conn, ...prev])
      setForm({ name: '', connection_type: 'docker', configJson: '{}', secret: '' })
      toast.success('Connection created')
    } catch (err) {
      toast.error(err.message || 'Failed to create connection')
    } finally {
      setCreating(false)
    }
  }

  const handleTest = async (id) => {
    setTestingId(id)
    try {
      const result = await infra.testConnection(id)
      toast[result.status === 'connected' ? 'success' : 'error'](`${result.status}: ${result.detail || ''}`)
      load()
    } catch (err) {
      toast.error(err.message || 'Test failed')
    } finally {
      setTestingId(null)
    }
  }

  const handleToggle = async (conn) => {
    try {
      const updated = await infra.updateConnection(conn.id, { enabled: !conn.enabled })
      setConnections((prev) => prev.map((c) => (c.id === conn.id ? updated : c)))
    } catch (err) {
      toast.error(err.message || 'Failed to update connection')
    }
  }

  const handleDelete = async (id) => {
    try {
      await infra.deleteConnection(id)
      setConnections((prev) => prev.filter((c) => c.id !== id))
      toast.success('Connection deleted')
    } catch (err) {
      toast.error(err.message || 'Failed to delete connection')
    }
  }

  if (loading) return <LoadingState label="Loading connections..." />
  if (error) return <ErrorState message={error} onRetry={load} />

  return (
    <div className="space-y-6">
      {isAdmin && (
        <Card className="p-5">
          <h3 className="text-sm font-semibold text-slate-200 mb-3">Add connection</h3>
          <form onSubmit={handleCreate} className="grid md:grid-cols-2 gap-3">
            <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="Connection name" className="bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200" />
            <select value={form.connection_type} onChange={(e) => setForm({ ...form, connection_type: e.target.value })}
              className="bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200">
              {CONNECTION_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
            <input value={form.configJson} onChange={(e) => setForm({ ...form, configJson: e.target.value })}
              placeholder='Config JSON, e.g. {"base_url": "unix:///var/run/docker.sock"}'
              className="bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200 md:col-span-2 font-mono text-xs" />
            <input type="password" value={form.secret} onChange={(e) => setForm({ ...form, secret: e.target.value })}
              placeholder="Secret / token (optional, encrypted at rest)"
              className="bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200 md:col-span-2" />
            <button type="submit" disabled={creating}
              className="inline-flex items-center justify-center gap-2 px-4 py-2 rounded-lg bg-cyan-500/20 text-cyan-300 text-sm font-medium hover:bg-cyan-500/30 md:col-span-2 disabled:opacity-50">
              <Plus size={14} /> {creating ? 'Creating...' : 'Create connection'}
            </button>
          </form>
        </Card>
      )}
      {!isAdmin && (
        <p className="text-xs text-slate-500">Only organization admins can create, edit, test, or delete connections. You can view their status below.</p>
      )}

      {connections.length === 0 ? (
        <EmptyState icon={Server} title="No connections yet" description="Add your first Docker, Kubernetes, or CI/CD connection above." />
      ) : (
        <div className="space-y-3">
          {connections.map((conn) => (
            <Card key={conn.id} className="p-4 flex items-center justify-between gap-3 flex-wrap">
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-slate-200">{conn.name}</span>
                  <span className="text-xs text-slate-500">({conn.connection_type})</span>
                  <StatusPill status={conn.status} />
                  {conn.secret_configured && <span className="text-[10px] text-slate-500">secret configured</span>}
                </div>
                <p className="text-xs text-slate-500 mt-1">
                  {conn.status_detail || 'Not yet tested.'} {conn.last_checked_at && `· checked ${formatDateTime(conn.last_checked_at)}`}
                </p>
              </div>
              {isAdmin && (
                <div className="flex items-center gap-2">
                  <button onClick={() => handleTest(conn.id)} disabled={testingId === conn.id}
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-white/15 text-slate-300 text-xs hover:bg-white/5 disabled:opacity-50">
                    <PlayCircle size={13} /> {testingId === conn.id ? 'Testing...' : 'Test'}
                  </button>
                  <button onClick={() => handleToggle(conn)}
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-white/15 text-slate-300 text-xs hover:bg-white/5">
                    {conn.enabled ? <ToggleRight size={13} /> : <ToggleLeft size={13} />} {conn.enabled ? 'Enabled' : 'Disabled'}
                  </button>
                  <button onClick={() => handleDelete(conn.id)}
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-red-500/20 text-red-300 text-xs hover:bg-red-500/10">
                    <Trash2 size={13} /> Delete
                  </button>
                </div>
              )}
            </Card>
          ))}
        </div>
      )}
    </div>
  )
}
