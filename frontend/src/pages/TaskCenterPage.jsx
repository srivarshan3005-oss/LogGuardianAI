import { useCallback, useEffect, useState } from 'react'
import { Activity, Ban, CheckCircle2, Clock3, RefreshCw, XCircle, ChevronDown, ChevronRight } from 'lucide-react'
import apiClient from '../api/apiClient'
import Card from '../components/Card'
import LoadingState from '../components/LoadingState'
import EmptyState from '../components/EmptyState'
import { useToast } from '../hooks/useToast'

const ACTIVE = new Set(['pending', 'running'])
const statusStyle = {
  completed: 'text-emerald-300 bg-emerald-500/10 border-emerald-500/30',
  failed: 'text-red-300 bg-red-500/10 border-red-500/30',
  cancelled: 'text-slate-400 bg-white/5 border-white/10',
  running: 'text-cyan-300 bg-cyan-500/10 border-cyan-500/30',
  pending: 'text-amber-300 bg-amber-500/10 border-amber-500/30',
}

function Status({ value }) {
  const Icon = value === 'completed' ? CheckCircle2 : value === 'failed' ? XCircle : value === 'cancelled' ? Ban : value === 'pending' ? Clock3 : Activity
  return <span className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[10px] uppercase ${statusStyle[value] || statusStyle.pending}`}><Icon size={11} />{value}</span>
}

export default function TaskCenterPage() {
  const toast = useToast()
  const [tasks, setTasks] = useState([])
  const [loading, setLoading] = useState(true)
  const [expanded, setExpanded] = useState(null)
  const [details, setDetails] = useState({})
  const [busy, setBusy] = useState(null)

  const load = useCallback(async () => {
    try {
      const { data } = await apiClient.get('/tasks', { params: { limit: 100 } })
      setTasks(data.items || [])
    } catch (error) {
      toast.error(error.message || 'Unable to load tasks')
    } finally {
      setLoading(false)
    }
  }, [toast])

  useEffect(() => { load() }, [load])
  useEffect(() => {
    if (!tasks.some((task) => ACTIVE.has(task.status))) return undefined
    const timer = window.setInterval(load, 2500)
    return () => window.clearInterval(timer)
  }, [tasks, load])

  async function toggle(task) {
    if (expanded === task.id) { setExpanded(null); return }
    setExpanded(task.id)
    if (details[task.id]) return
    try {
      const { data } = await apiClient.get(`/tasks/${task.id}`)
      setDetails((current) => ({ ...current, [task.id]: data }))
    } catch (error) { toast.error(error.message || 'Unable to load task details') }
  }

  async function cancel(task) {
    setBusy(task.id)
    try {
      await apiClient.post(`/tasks/${task.id}/cancel`)
      toast.success('Cancellation requested')
      await load()
      setDetails((current) => { const next = { ...current }; delete next[task.id]; return next })
    } catch (error) { toast.error(error.message || 'Unable to cancel task') }
    finally { setBusy(null) }
  }

  const activeCount = tasks.filter((task) => ACTIVE.has(task.status)).length
  return (
    <div className="max-w-6xl mx-auto space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div><h1 className="text-xl font-semibold text-slate-100">Task centre</h1><p className="text-xs text-slate-500 mt-1">Inspect your persisted agent and workflow executions.</p></div>
        <button onClick={load} className="inline-flex items-center gap-2 rounded-lg border border-white/10 px-3 py-2 text-xs text-slate-300 hover:bg-white/5"><RefreshCw size={13} /> Refresh</button>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
        <Card className="p-3"><p className="text-[10px] uppercase text-slate-500">Your tasks</p><p className="text-2xl text-slate-100 mt-1">{tasks.length}</p></Card>
        <Card className="p-3"><p className="text-[10px] uppercase text-slate-500">Active</p><p className="text-2xl text-cyan-300 mt-1">{activeCount}</p></Card>
        <Card className="p-3"><p className="text-[10px] uppercase text-slate-500">Completed</p><p className="text-2xl text-emerald-300 mt-1">{tasks.filter((task) => task.status === 'completed').length}</p></Card>
      </div>
      {loading ? <LoadingState label="Loading task history..." /> : tasks.length === 0 ? <EmptyState icon={Activity} title="No tasks yet" description="Agent runs and workflow executions initiated by you will appear here." /> : (
        <div className="space-y-2">
          {tasks.map((task) => {
            const detail = details[task.id]
            return <Card key={task.id} className="p-3">
              <div className="flex items-start gap-3">
                <button onClick={() => toggle(task)} aria-expanded={expanded === task.id} className="mt-1 text-slate-500 hover:text-slate-200">{expanded === task.id ? <ChevronDown size={15} /> : <ChevronRight size={15} />}</button>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2"><p className="text-xs font-medium text-slate-200 truncate">{task.title}</p><span className="rounded border border-white/10 px-1.5 py-0.5 text-[9px] uppercase text-slate-500">{task.kind}</span><Status value={task.status} /></div>
                  <p className="mt-1 text-[10px] text-slate-600">{new Date(task.created_at).toLocaleString()} · {task.id}</p>
                  {task.progress && <p className="mt-1 text-[10px] text-slate-500">{task.progress.completed} of {task.progress.total} agents completed</p>}
                  {task.error && <p className="mt-1 text-[11px] text-red-300">{task.error}</p>}
                </div>
                {task.kind === 'workflow' && ACTIVE.has(task.status) && <button onClick={() => cancel(task)} disabled={busy === task.id} className="rounded-lg border border-red-500/20 px-2 py-1 text-[10px] text-red-300 hover:bg-red-500/10 disabled:opacity-50">{busy === task.id ? 'Requesting…' : 'Cancel'}</button>}
              </div>
              {expanded === task.id && <div className="ml-7 mt-3 border-t border-white/10 pt-3">
                {!detail ? <p className="text-[11px] text-slate-500">Loading details…</p> : (detail.steps || detail.agents || []).length === 0 ? <p className="text-[11px] text-slate-500">No step details were recorded.</p> : <div className="space-y-2">{(detail.steps || detail.agents || []).map((item, index) => <div key={item.id || item.step_id || item.name || index} className="rounded-lg border border-white/10 p-2"><div className="flex flex-wrap items-center justify-between gap-2"><span className="text-[11px] text-slate-300">{item.name || item.step_id || item.name}</span><Status value={item.status} /></div>{item.error && <p className="mt-1 text-[10px] text-red-300">{item.error}</p>}{item.reasoning_summary && <p className="mt-1 text-[10px] text-slate-500">{item.reasoning_summary}</p>}</div>)}</div>}
              </div>}
            </Card>
          })}
        </div>
      )}
    </div>
  )
}
