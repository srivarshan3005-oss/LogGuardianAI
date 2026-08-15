import { useState, useCallback, useEffect, useRef } from 'react'
import {
  MessageSquare, LayoutDashboard, Plus, Trash2, Send, Loader2, Bot, Shield, Gauge, Flame,
  ShieldAlert, ListTree, Activity, CheckCircle2, XCircle,
} from 'lucide-react'
import LoadingState from '../LoadingState'
import EmptyState from '../EmptyState'
import Card from '../Card'
import * as repositoryService from '../../services/repositoryService'
import { useToast } from '../../hooks/useToast'

const INNER_TABS = [
  { id: 'ask', label: 'Ask agents', icon: MessageSquare },
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
]

const AGENT_META = {
  repository: { label: 'Repository', icon: Bot, color: 'text-cyan-300 bg-cyan-500/15 border-cyan-500/30' },
  code_analysis: { label: 'Code Analysis', icon: ListTree, color: 'text-violet-300 bg-violet-500/15 border-violet-500/30' },
  security: { label: 'Security', icon: Shield, color: 'text-red-300 bg-red-500/15 border-red-500/30' },
  performance: { label: 'Performance', icon: Gauge, color: 'text-amber-300 bg-amber-500/15 border-amber-500/30' },
  incident: { label: 'Incident', icon: ShieldAlert, color: 'text-orange-300 bg-orange-500/15 border-orange-500/30' },
}

function AgentBadge({ name }) {
  const meta = AGENT_META[name] || { label: name, icon: Bot, color: 'text-slate-400 bg-white/5 border-white/10' }
  const Icon = meta.icon
  return (
    <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md border text-[9px] font-semibold uppercase tracking-wide ${meta.color}`}>
      <Icon size={10} /> {meta.label}
    </span>
  )
}

function StatusBadge({ status }) {
  const styles = {
    completed: 'text-emerald-300 bg-emerald-500/15 border-emerald-500/30',
    failed: 'text-red-300 bg-red-500/15 border-red-500/30',
    pending: 'text-slate-400 bg-white/5 border-white/10',
    running: 'text-cyan-300 bg-cyan-500/15 border-cyan-500/30',
  }
  const Icon = status === 'completed' ? CheckCircle2 : status === 'failed' ? XCircle : Activity
  return (
    <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md border text-[9px] font-semibold uppercase tracking-wide ${styles[status] || styles.pending}`}>
      <Icon size={10} /> {status}
    </span>
  )
}

/** Renders one coordinator reply: merged answer, the agents that
 * contributed, and (once fetched) each agent's reasoning summary — the
 * "agent reasoning summary" + "agent outputs" the Multi-Agent Dashboard
 * spec asks for, surfaced inline for whichever run produced this message. */
function RunDetail({ repoId, runId }) {
  const toast = useToast()
  const [run, setRun] = useState(null)
  const [loading, setLoading] = useState(false)
  const [expanded, setExpanded] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setRun(await repositoryService.getAgentRun(repoId, runId))
    } catch (err) {
      toast.error(err.message || 'Failed to load agent run detail')
    } finally {
      setLoading(false)
    }
  }, [repoId, runId, toast])

  function toggle() {
    const next = !expanded
    setExpanded(next)
    if (next && !run) load()
  }

  return (
    <div className="mt-1.5">
      <button onClick={toggle} className="text-[10px] text-slate-500 hover:text-cyan-300 underline underline-offset-2">
        {expanded ? 'Hide agent breakdown' : 'Show agent breakdown'}
      </button>
      {expanded && (
        <div className="mt-1.5 space-y-1.5">
          {loading && <LoadingState label="Loading agent breakdown..." />}
          {run && run.tasks.map((t) => (
            <div key={t.id} className="p-2 rounded-lg border border-white/10 bg-white/[0.02]">
              <div className="flex items-center justify-between gap-2 mb-1">
                <AgentBadge name={t.agent_name} />
                <StatusBadge status={t.status} />
              </div>
              <p className="text-[10px] text-slate-500 italic">{t.reasoning_summary}</p>
              {t.error && <p className="text-[10px] text-red-400 mt-1">{t.error}</p>}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/** Ask sub-tab: session list on the left, active thread on the right —
 * same shape as AssistantPanel's ChatTab, but every coordinator reply can
 * be expanded into its per-agent execution breakdown. The first message
 * sent creates a session automatically. */
function AskTab({ repoId }) {
  const toast = useToast()
  const [sessions, setSessions] = useState(null)
  const [sessionsLoading, setSessionsLoading] = useState(false)
  const [activeId, setActiveId] = useState(null)
  const [active, setActive] = useState(null)
  const [activeLoading, setActiveLoading] = useState(false)
  const [draft, setDraft] = useState('')
  const [forceAgents, setForceAgents] = useState([])
  const [sending, setSending] = useState(false)
  const bottomRef = useRef(null)

  const loadSessions = useCallback(async () => {
    setSessionsLoading(true)
    try {
      setSessions(await repositoryService.listAgentSessions(repoId))
    } catch (err) {
      toast.error(err.message || 'Failed to load agent sessions')
    } finally {
      setSessionsLoading(false)
    }
  }, [repoId, toast])

  useEffect(() => { loadSessions() }, [loadSessions])
  useEffect(() => { bottomRef.current?.scrollIntoView?.({ block: 'nearest' }) }, [active])

  const selectSession = useCallback(async (id) => {
    setActiveId(id)
    setActiveLoading(true)
    try {
      setActive(await repositoryService.getAgentSession(repoId, id))
    } catch (err) {
      toast.error(err.message || 'Failed to load session')
    } finally {
      setActiveLoading(false)
    }
  }, [repoId, toast])

  async function deleteSession(id, e) {
    e.stopPropagation()
    try {
      await repositoryService.deleteAgentSession(repoId, id)
      if (activeId === id) { setActiveId(null); setActive(null) }
      await loadSessions()
    } catch (err) {
      toast.error(err.message || 'Failed to delete session')
    }
  }

  function toggleForceAgent(name) {
    setForceAgents((prev) => (prev.includes(name) ? prev.filter((a) => a !== name) : [...prev, name]))
  }

  async function send() {
    const message = draft.trim()
    if (!message || sending) return
    setSending(true)
    setDraft('')
    try {
      let sessionId = activeId
      if (!sessionId) {
        const session = await repositoryService.createAgentSession(repoId)
        sessionId = session.id
        setActiveId(sessionId)
      }
      const detail = await repositoryService.postAgentSessionMessage(
        repoId, sessionId, message, undefined, forceAgents.length ? forceAgents : undefined,
      )
      setActive(detail)
      await loadSessions()
    } catch (err) {
      toast.error(err.message || 'Failed to send message')
      setDraft(message)
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
      <div className="md:col-span-1">
        <button
          onClick={() => { setActiveId(null); setActive(null) }}
          className="w-full flex items-center justify-center gap-1.5 mb-2 px-3 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25"
        >
          <Plus size={12} /> New session
        </button>
        {sessionsLoading && !sessions && <LoadingState label="Loading sessions..." />}
        <div className="space-y-1 max-h-96 overflow-auto">
          {(sessions || []).map((s) => (
            <button
              key={s.id}
              onClick={() => selectSession(s.id)}
              className={`w-full flex items-center justify-between text-left p-2 rounded-lg border text-[11px] ${
                activeId === s.id ? 'border-cyan-500/40 bg-cyan-500/10' : 'border-white/10 bg-white/[0.02] hover:border-white/20'
              }`}
            >
              <span className="truncate text-slate-300">{s.title || 'Untitled session'}</span>
              <Trash2 size={12} className="text-slate-600 hover:text-red-400 shrink-0 ml-2" onClick={(e) => deleteSession(s.id, e)} />
            </button>
          ))}
          {sessions && sessions.length === 0 && (
            <p className="text-[11px] text-slate-600 italic px-1">No sessions yet — send a message to start one.</p>
          )}
        </div>
      </div>

      <div className="md:col-span-2 flex flex-col">
        <div className="flex flex-wrap gap-1 mb-2">
          {Object.keys(AGENT_META).map((name) => (
            <button
              key={name}
              onClick={() => toggleForceAgent(name)}
              title="Force-route this request to this agent (skips keyword routing)"
              className={`transition-opacity ${forceAgents.includes(name) ? 'opacity-100' : 'opacity-40 hover:opacity-70'}`}
            >
              <AgentBadge name={name} />
            </button>
          ))}
        </div>

        <div className="flex-1 min-h-64 max-h-96 overflow-auto rounded-lg border border-white/10 bg-white/[0.02] p-3 space-y-3">
          {activeLoading && <LoadingState label="Loading session..." />}
          {!activeLoading && !active && (
            <p className="text-[11px] text-slate-600 italic">
              Ask a question — e.g. "is this repository secure?" or "any technical debt or hotspots?" — and
              the Planner Agent will route it to the right specialist(s).
            </p>
          )}
          {active && active.messages.map((m) => (
            <div key={m.id} className={m.role === 'user' ? 'text-right' : ''}>
              <div className={`inline-block max-w-[90%] text-left px-3 py-2 rounded-xl text-xs ${
                m.role === 'user' ? 'bg-cyan-500/15 border border-cyan-500/30 text-cyan-100' : 'bg-white/5 border border-white/10 text-slate-300'
              }`}>
                {m.content}
                {m.role === 'coordinator' && m.run_id && <RunDetail repoId={repoId} runId={m.run_id} />}
              </div>
            </div>
          ))}
          <div ref={bottomRef} />
        </div>

        <form onSubmit={(e) => { e.preventDefault(); send() }} className="flex items-center gap-2 mt-2">
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Ask the multi-agent framework..."
            className="flex-1 bg-white/5 border border-white/10 rounded-lg px-3 py-1.5 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
          />
          <button
            type="submit"
            disabled={sending || !draft.trim()}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25 disabled:opacity-40"
          >
            {sending ? <Loader2 size={12} className="animate-spin" /> : <Send size={12} />}
            Send
          </button>
        </form>
      </div>
    </div>
  )
}

/** Dashboard sub-tab: active agents, per-agent task status, and the
 * execution timeline / recent-run history — read straight off
 * GET /agents/dashboard. */
function DashboardTab({ repoId }) {
  const toast = useToast()
  const [dashboard, setDashboard] = useState(null)
  const [loading, setLoading] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setDashboard(await repositoryService.getAgentDashboard(repoId))
    } catch (err) {
      toast.error(err.message || 'Failed to load agent dashboard')
    } finally {
      setLoading(false)
    }
  }, [repoId, toast])

  useEffect(() => { load() }, [load])

  if (loading && !dashboard) return <LoadingState label="Loading multi-agent dashboard..." />
  if (!dashboard) return null
  if (dashboard.total_runs === 0) {
    return (
      <EmptyState
        icon={Flame}
        title="No agent runs yet"
        description="Ask the multi-agent framework a question in the Ask tab to see execution history here."
      />
    )
  }

  return (
    <div className="space-y-4">
      <Card className="p-4">
        <p className="text-[10px] text-slate-500 uppercase tracking-wide mb-2">Active agents</p>
        <div className="flex flex-wrap gap-1.5">
          {dashboard.active_agents.map((a) => <AgentBadge key={a} name={a} />)}
        </div>
      </Card>

      <Card className="p-4">
        <p className="text-[10px] text-slate-500 uppercase tracking-wide mb-2">Task status by agent</p>
        <div className="space-y-1.5">
          {dashboard.task_status.map((row) => (
            <div key={row.agent_name} className="flex items-center justify-between text-[11px] p-2 rounded-lg border border-white/10 bg-white/[0.02]">
              <AgentBadge name={row.agent_name} />
              <span className="text-slate-400">
                {row.completed} completed
                {row.failed > 0 && <span className="text-red-400"> · {row.failed} failed</span>}
                {' · avg confidence '}{row.average_confidence}%
              </span>
            </div>
          ))}
        </div>
      </Card>

      <Card className="p-4">
        <p className="text-[10px] text-slate-500 uppercase tracking-wide mb-2">
          Execution timeline ({dashboard.total_runs} total run{dashboard.total_runs === 1 ? '' : 's'})
        </p>
        <div className="space-y-1.5 max-h-96 overflow-auto">
          {dashboard.execution_timeline.map((run) => (
            <div key={run.id} className="p-2 rounded-lg border border-white/10 bg-white/[0.02]">
              <div className="flex items-center justify-between gap-2 mb-1">
                <span className="text-[11px] text-slate-300 truncate">{run.request_text}</span>
                <StatusBadge status={run.status} />
              </div>
              <div className="flex items-center justify-between">
                <div className="flex flex-wrap gap-1">
                  {run.agents_used.map((a) => <AgentBadge key={a} name={a} />)}
                </div>
                <span className="text-[10px] text-slate-600">{new Date(run.created_at).toLocaleString()}</span>
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  )
}

export default function MultiAgentPanel({ repoId }) {
  const [innerTab, setInnerTab] = useState('ask')

  return (
    <div>
      <div className="flex flex-wrap gap-1 mb-3">
        {INNER_TABS.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setInnerTab(tab.id)}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium transition-colors ${
              innerTab === tab.id ? 'bg-violet-500/20 text-violet-300' : 'text-slate-500 hover:bg-white/5'
            }`}
          >
            <tab.icon size={12} />
            {tab.label}
          </button>
        ))}
      </div>

      {innerTab === 'ask' && <AskTab repoId={repoId} />}
      {innerTab === 'dashboard' && <DashboardTab repoId={repoId} />}
    </div>
  )
}
