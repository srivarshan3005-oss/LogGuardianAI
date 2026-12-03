import { useState, useCallback, useEffect } from 'react'
import {
  LayoutDashboard, ListChecks, Plus, Trash2, Play, Copy, Pencil, Power, PowerOff, Loader2,
  CheckCircle2, XCircle, Activity, Clock, AlertTriangle, ChevronDown, ChevronRight, Ban, Bell,
} from 'lucide-react'
import LoadingState from '../LoadingState'
import EmptyState from '../EmptyState'
import Card from '../Card'
import * as repositoryService from '../../services/repositoryService'
import { useToast } from '../../hooks/useToast'

const INNER_TABS = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'workflows', label: 'Workflows', icon: ListChecks },
]

const TRIGGER_LABELS = {
  manual: 'Manual', repository_sync: 'On repository sync', commit: 'On commit',
  scheduled: 'Scheduled', incident_risk: 'Incident risk threshold', health_score: 'Health score threshold',
}

const RUN_STATUS_STYLES = {
  completed: 'text-emerald-300 bg-emerald-500/15 border-emerald-500/30',
  failed: 'text-red-300 bg-red-500/15 border-red-500/30',
  cancelled: 'text-slate-400 bg-white/5 border-white/10',
  pending: 'text-slate-400 bg-white/5 border-white/10',
  running: 'text-cyan-300 bg-cyan-500/15 border-cyan-500/30',
  skipped: 'text-amber-300 bg-amber-500/15 border-amber-500/30',
}

function StatusBadge({ status }) {
  const Icon = status === 'completed' ? CheckCircle2
    : status === 'failed' ? XCircle
      : status === 'cancelled' ? Ban
        : status === 'skipped' ? AlertTriangle
          : Activity
  return (
    <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md border text-[9px] font-semibold uppercase tracking-wide ${RUN_STATUS_STYLES[status] || RUN_STATUS_STYLES.pending}`}>
      <Icon size={10} /> {status}
    </span>
  )
}

function StatCard({ label, value, accent }) {
  return (
    <Card className="p-3">
      <p className="text-[10px] text-slate-500 uppercase tracking-wide mb-1">{label}</p>
      <p className={`text-xl font-semibold ${accent || 'text-slate-100'}`}>{value}</p>
    </Card>
  )
}

function emptyStep() {
  return { id: `step-${Math.random().toString(36).slice(2, 8)}`, type: '', name: '', config: '{}', onFailure: 'stop', maxAttempts: 1, dependsOn: [] }
}

function blankForm(repoId) {
  return {
    repository_id: repoId, name: '', description: '', trigger_type: 'manual', trigger_config: '{}',
    steps: [emptyStep()],
  }
}

/** Converts the editor's per-step string fields (config JSON text, etc.)
 * into the API's WorkflowStepDefinition shape, raising a friendly error if
 * a step's config isn't valid JSON. */
function stepsToPayload(steps) {
  return steps.map((s) => {
    let config = {}
    try {
      config = s.config?.trim() ? JSON.parse(s.config) : {}
    } catch {
      throw new Error(`Step "${s.name || s.id}": config must be valid JSON`)
    }
    return {
      id: s.id, type: s.type, name: s.name || undefined, config,
      on_failure: s.onFailure || 'stop', max_attempts: Number(s.maxAttempts) || 1, depends_on: s.dependsOn || [],
    }
  })
}

function RunStepList({ steps }) {
  return (
    <div className="space-y-1.5 mt-2">
      {steps.map((s) => (
        <div key={s.id} className="p-2 rounded-lg border border-white/10 bg-white/[0.02]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] text-slate-300">{s.name || s.step_type}</span>
            <StatusBadge status={s.status} />
          </div>
          <p className="text-[10px] text-slate-600">{s.step_type} · attempt(s): {s.attempts}</p>
          {s.error && <p className="text-[10px] text-red-400 mt-1">{s.error}</p>}
        </div>
      ))}
    </div>
  )
}

/** One workflow's expandable run history — lazily fetches runs, and each
 * run can be expanded further into its per-step results (polls while a
 * run is still pending/running so status updates without a manual refresh). */
function RunHistory({ workflowId, onCancelled }) {
  const toast = useToast()
  const [runs, setRuns] = useState(null)
  const [loading, setLoading] = useState(false)
  const [expandedRunId, setExpandedRunId] = useState(null)
  const [runDetail, setRunDetail] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setRuns(await repositoryService.listWorkflowRuns(workflowId))
    } catch (err) {
      toast.error(err.message || 'Failed to load run history')
    } finally {
      setLoading(false)
    }
  }, [workflowId, toast])

  useEffect(() => { load() }, [load])

  useEffect(() => {
    if (!runs || !runs.some((r) => r.status === 'pending' || r.status === 'running')) return undefined
    const t = setInterval(load, 1500)
    return () => clearInterval(t)
  }, [runs, load])

  async function toggle(runId) {
    if (expandedRunId === runId) { setExpandedRunId(null); return }
    setExpandedRunId(runId)
    try {
      setRunDetail(await repositoryService.getWorkflowRun(workflowId, runId))
    } catch (err) {
      toast.error(err.message || 'Failed to load run detail')
    }
  }

  async function cancel(runId) {
    try {
      await repositoryService.cancelWorkflowRun(workflowId, runId)
      toast.success('Cancellation requested')
      load()
      onCancelled?.()
    } catch (err) {
      toast.error(err.message || 'Failed to cancel run')
    }
  }

  if (loading && !runs) return <LoadingState label="Loading run history..." />
  if (!runs || runs.length === 0) {
    return <p className="text-[11px] text-slate-600 italic py-2">No executions yet — run this workflow to see history here.</p>
  }

  return (
    <div className="space-y-1.5 max-h-80 overflow-auto">
      {runs.map((run) => (
        <div key={run.id} className="rounded-lg border border-white/10 bg-white/[0.02]">
          <button onClick={() => toggle(run.id)} className="w-full flex items-center justify-between gap-2 p-2 text-left">
            <span className="flex items-center gap-1.5 text-[11px] text-slate-300">
              {expandedRunId === run.id ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
              {TRIGGER_LABELS[run.trigger_type] || run.trigger_type}
            </span>
            <span className="flex items-center gap-2">
              <span className="text-[10px] text-slate-600">{new Date(run.created_at).toLocaleString()}</span>
              <StatusBadge status={run.status} />
            </span>
          </button>
          {expandedRunId === run.id && (
            <div className="px-2 pb-2">
              {(run.status === 'pending' || run.status === 'running') && (
                <button
                  onClick={() => cancel(run.id)}
                  className="flex items-center gap-1 text-[10px] text-red-400 hover:text-red-300 mb-1"
                >
                  <Ban size={11} /> Cancel run
                </button>
              )}
              {run.error && <p className="text-[10px] text-red-400">{run.error}</p>}
              {runDetail && runDetail.id === run.id
                ? <RunStepList steps={runDetail.steps} />
                : <LoadingState label="Loading steps..." />}
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

/** Create/edit form for a workflow: trigger config + an ordered list of
 * steps, each configured with a step-type dropdown (populated from
 * GET /workflows/step-types, the same catalog the engine validates
 * against) and a raw JSON config field. */
function WorkflowEditor({ repoId, stepTypes, triggerTypes, initial, onSaved, onCancel }) {
  const toast = useToast()
  const [form, setForm] = useState(() => initial || blankForm(repoId))
  const [saving, setSaving] = useState(false)

  function updateStep(idx, patch) {
    setForm((f) => ({ ...f, steps: f.steps.map((s, i) => (i === idx ? { ...s, ...patch } : s)) }))
  }
  function addStep() {
    setForm((f) => ({ ...f, steps: [...f.steps, emptyStep()] }))
  }
  function removeStep(idx) {
    setForm((f) => {
      const removedId = f.steps[idx]?.id
      return { ...f, steps: f.steps.filter((_, i) => i !== idx).map((step) => ({ ...step, dependsOn: (step.dependsOn || []).filter((id) => id !== removedId) })) }
    })
  }

  async function save() {
    if (!form.name.trim()) { toast.error('Name is required'); return }
    if (form.steps.some((s) => !s.type)) { toast.error('Every step needs a type'); return }
    let triggerConfig = {}
    try {
      triggerConfig = form.trigger_config?.trim() ? JSON.parse(form.trigger_config) : {}
    } catch {
      toast.error('Trigger config must be valid JSON')
      return
    }
    let steps
    try {
      steps = stepsToPayload(form.steps)
    } catch (err) {
      toast.error(err.message)
      return
    }

    setSaving(true)
    try {
      const payload = {
        repository_id: repoId, name: form.name.trim(), description: form.description,
        trigger_type: form.trigger_type, trigger_config: triggerConfig, steps,
      }
      const saved = initial
        ? await repositoryService.updateWorkflow(initial.workflowId, payload)
        : await repositoryService.createWorkflow(payload)
      toast.success(initial ? 'Workflow updated' : 'Workflow created')
      onSaved(saved)
    } catch (err) {
      const detail = err?.response?.data?.detail
      const msg = Array.isArray(detail?.errors) ? detail.errors.join('; ') : (err.message || 'Failed to save workflow')
      toast.error(msg)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Card className="p-4 space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="text-[10px] text-slate-500 uppercase tracking-wide">Name</label>
          <input
            value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })}
            placeholder="e.g. Nightly health check"
            className="w-full mt-1 bg-white/5 border border-white/10 rounded-lg px-3 py-1.5 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
          />
        </div>
        <div>
          <label className="text-[10px] text-slate-500 uppercase tracking-wide">Trigger</label>
          <select
            value={form.trigger_type} onChange={(e) => setForm({ ...form, trigger_type: e.target.value })}
            className="w-full mt-1 bg-white/5 border border-white/10 rounded-lg px-3 py-1.5 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
          >
            {(triggerTypes.length ? triggerTypes : Object.keys(TRIGGER_LABELS)).map((t) => (
              <option key={t} value={t}>{TRIGGER_LABELS[t] || t}</option>
            ))}
          </select>
        </div>
      </div>

      <div>
        <label className="text-[10px] text-slate-500 uppercase tracking-wide">Description</label>
        <input
          value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })}
          className="w-full mt-1 bg-white/5 border border-white/10 rounded-lg px-3 py-1.5 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
        />
      </div>

      {form.trigger_type !== 'manual' && (
        <div>
          <label className="text-[10px] text-slate-500 uppercase tracking-wide">
            Trigger config (JSON — e.g. {'{"interval_minutes": 60}'} for scheduled, {'{"operator": ">=", "value": 70, "cooldown_minutes": 60}'} for risk/health)
          </label>
          <textarea
            value={form.trigger_config} onChange={(e) => setForm({ ...form, trigger_config: e.target.value })}
            rows={2}
            className="w-full mt-1 bg-white/5 border border-white/10 rounded-lg px-3 py-1.5 text-[11px] font-mono text-slate-200 outline-none focus:border-cyan-500/50"
          />
        </div>
      )}

      <div>
        <div className="flex items-center justify-between mb-1.5">
          <label className="text-[10px] text-slate-500 uppercase tracking-wide">Workflow steps and dependencies</label>
          <button onClick={addStep} className="flex items-center gap-1 text-[10px] text-cyan-300 hover:text-cyan-200">
            <Plus size={11} /> Add step
          </button>
        </div>
        <div className="space-y-2">
          {form.steps.map((s, idx) => (
            <div key={s.id} className="p-2.5 rounded-lg border border-white/10 bg-white/[0.02] space-y-1.5">
              <div className="flex items-center gap-2">
                <span className="text-[10px] text-slate-600 w-4">{idx + 1}.</span>
                <select
                  value={s.type} onChange={(e) => updateStep(idx, { type: e.target.value })}
                  className="flex-1 bg-white/5 border border-white/10 rounded-lg px-2 py-1 text-[11px] text-slate-200 outline-none focus:border-cyan-500/50"
                >
                  <option value="">Select step type...</option>
                  {stepTypes.map((t) => <option key={t} value={t}>{t}</option>)}
                </select>
                <select
                  value={s.onFailure} onChange={(e) => updateStep(idx, { onFailure: e.target.value })}
                  className="bg-white/5 border border-white/10 rounded-lg px-2 py-1 text-[11px] text-slate-200 outline-none focus:border-cyan-500/50"
                >
                  <option value="stop">Stop on failure</option>
                  <option value="continue">Continue on failure</option>
                </select>
                <input
                  type="number" min={1} value={s.maxAttempts} onChange={(e) => updateStep(idx, { maxAttempts: e.target.value })}
                  title="Max attempts" className="w-14 bg-white/5 border border-white/10 rounded-lg px-2 py-1 text-[11px] text-slate-200 outline-none focus:border-cyan-500/50"
                />
                <button onClick={() => removeStep(idx)} className="text-slate-600 hover:text-red-400">
                  <Trash2 size={13} />
                </button>
              </div>
              <input
                value={s.name} onChange={(e) => updateStep(idx, { name: e.target.value })}
                placeholder="Step label (optional)"
                className="w-full bg-white/5 border border-white/10 rounded-lg px-2 py-1 text-[11px] text-slate-200 outline-none focus:border-cyan-500/50"
              />
              <label className="block text-[10px] text-slate-500">
                Dependencies (this step runs after selected steps)
                <select
                  multiple
                  value={s.dependsOn || []}
                  onChange={(e) => updateStep(idx, { dependsOn: Array.from(e.target.selectedOptions, (option) => option.value) })}
                  aria-label={`Dependencies for ${s.name || `step ${idx + 1}`}`}
                  className="w-full mt-1 min-h-12 bg-white/5 border border-white/10 rounded-lg px-2 py-1 text-[10px] text-slate-200 outline-none focus:border-cyan-500/50"
                >
                  {form.steps.filter((candidate) => candidate.id !== s.id).map((candidate, candidateIndex) => (
                    <option key={candidate.id} value={candidate.id}>{candidate.name || candidate.type || `Step ${candidateIndex + 1}`}</option>
                  ))}
                </select>
              </label>
              <textarea
                value={s.config} onChange={(e) => updateStep(idx, { config: e.target.value })}
                placeholder='Step config JSON, e.g. {"query": "TODO"}'
                rows={2}
                className="w-full bg-white/5 border border-white/10 rounded-lg px-2 py-1 text-[10px] font-mono text-slate-200 outline-none focus:border-cyan-500/50"
              />
            </div>
          ))}
        </div>
      </div>

      <div className="flex items-center gap-2 pt-1">
        <button
          onClick={save} disabled={saving}
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25 disabled:opacity-40"
        >
          {saving ? <Loader2 size={12} className="animate-spin" /> : null}
          {initial ? 'Save changes' : 'Create workflow'}
        </button>
        <button onClick={onCancel} className="px-3 py-1.5 rounded-lg text-xs font-medium text-slate-400 hover:bg-white/5">
          Cancel
        </button>
      </div>
    </Card>
  )
}

/** Workflows sub-tab: list of saved workflows with actions, an inline
 * create/edit form, and each row expands into its run history. */
function WorkflowsTab({ repoId }) {
  const toast = useToast()
  const [workflows, setWorkflows] = useState(null)
  const [loading, setLoading] = useState(false)
  const [stepTypes, setStepTypes] = useState([])
  const [triggerTypes, setTriggerTypes] = useState([])
  const [editing, setEditing] = useState(null)   // null | 'new' | { workflowId, ...form }
  const [expandedId, setExpandedId] = useState(null)
  const [runningId, setRunningId] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setWorkflows(await repositoryService.listWorkflows(repoId))
    } catch (err) {
      toast.error(err.message || 'Failed to load workflows')
    } finally {
      setLoading(false)
    }
  }, [repoId, toast])

  useEffect(() => { load() }, [load])
  useEffect(() => {
    repositoryService.listWorkflowStepTypes()
      .then((d) => { setStepTypes(d.step_types || []); setTriggerTypes(d.trigger_types || []) })
      .catch(() => {})
  }, [])

  async function toggleActive(wf) {
    try {
      const updated = wf.is_active
        ? await repositoryService.disableWorkflow(wf.id)
        : await repositoryService.enableWorkflow(wf.id)
      setWorkflows((prev) => prev.map((w) => (w.id === wf.id ? updated : w)))
    } catch (err) {
      toast.error(err.message || 'Failed to update workflow')
    }
  }

  async function remove(wf) {
    try {
      await repositoryService.deleteWorkflow(wf.id)
      toast.success('Workflow deleted')
      setWorkflows((prev) => prev.filter((w) => w.id !== wf.id))
    } catch (err) {
      toast.error(err.message || 'Failed to delete workflow')
    }
  }

  async function duplicate(wf) {
    try {
      const copy = await repositoryService.duplicateWorkflow(wf.id)
      toast.success('Workflow duplicated')
      setWorkflows((prev) => [copy, ...prev])
    } catch (err) {
      toast.error(err.message || 'Failed to duplicate workflow')
    }
  }

  async function run(wf) {
    setRunningId(wf.id)
    try {
      await repositoryService.runWorkflow(wf.id)
      toast.success('Workflow run started')
      setExpandedId(wf.id)
    } catch (err) {
      const detail = err?.response?.data?.detail
      toast.error((typeof detail === 'string' && detail) || err.message || 'Failed to start run')
    } finally {
      setRunningId(null)
    }
  }

  function startEdit(wf) {
    setEditing({
      workflowId: wf.id,
      name: wf.name, description: wf.description, repository_id: wf.repository_id,
      trigger_type: wf.trigger_type, trigger_config: JSON.stringify(wf.trigger_config || {}, null, 0),
      steps: (wf.steps || []).map((s) => ({
        id: s.id, type: s.type, name: s.name || '', config: JSON.stringify(s.config || {}, null, 0),
        onFailure: s.on_failure || 'stop', maxAttempts: s.max_attempts || 1, dependsOn: s.depends_on || [],
      })),
    })
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <p className="text-[11px] text-slate-500">
          {workflows ? `${workflows.length} workflow${workflows.length === 1 ? '' : 's'}` : ''}
        </p>
        {editing === null && (
          <button
            onClick={() => setEditing('new')}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25"
          >
            <Plus size={12} /> New workflow
          </button>
        )}
      </div>

      {editing !== null && (
        <WorkflowEditor
          repoId={repoId}
          stepTypes={stepTypes}
          triggerTypes={triggerTypes}
          initial={editing === 'new' ? null : editing}
          onCancel={() => setEditing(null)}
          onSaved={(saved) => {
            setEditing(null)
            setWorkflows((prev) => {
              const exists = prev?.some((w) => w.id === saved.id)
              return exists ? prev.map((w) => (w.id === saved.id ? saved : w)) : [saved, ...(prev || [])]
            })
          }}
        />
      )}

      {loading && !workflows && <LoadingState label="Loading workflows..." />}
      {workflows && workflows.length === 0 && editing === null && (
        <EmptyState
          icon={ListChecks}
          title="No workflows yet"
          description="Create a workflow to chain repository analysis, search, and AI steps into an automation."
        />
      )}

      <div className="space-y-2">
        {(workflows || []).map((wf) => (
          <Card key={wf.id} className="p-3">
            <div className="flex items-center justify-between gap-2">
              <button
                onClick={() => setExpandedId(expandedId === wf.id ? null : wf.id)}
                className="flex items-center gap-1.5 text-left flex-1 min-w-0"
              >
                {expandedId === wf.id ? <ChevronDown size={13} className="shrink-0" /> : <ChevronRight size={13} className="shrink-0" />}
                <span className="text-xs font-medium text-slate-200 truncate">{wf.name}</span>
                <span className={`shrink-0 px-1.5 py-0.5 rounded-md border text-[9px] font-semibold uppercase tracking-wide ${
                  wf.is_active ? 'text-emerald-300 bg-emerald-500/15 border-emerald-500/30' : 'text-slate-500 bg-white/5 border-white/10'
                }`}>
                  {wf.is_active ? 'active' : 'inactive'}
                </span>
              </button>
              <div className="flex items-center gap-1 shrink-0">
                <button onClick={() => run(wf)} disabled={!wf.is_active || runningId === wf.id} title="Run now"
                        className="p-1.5 rounded-lg text-cyan-300 hover:bg-cyan-500/15 disabled:opacity-30">
                  {runningId === wf.id ? <Loader2 size={13} className="animate-spin" /> : <Play size={13} />}
                </button>
                <button onClick={() => toggleActive(wf)} title={wf.is_active ? 'Disable' : 'Enable'}
                        className="p-1.5 rounded-lg text-slate-400 hover:bg-white/5">
                  {wf.is_active ? <PowerOff size={13} /> : <Power size={13} />}
                </button>
                <button onClick={() => startEdit(wf)} title="Edit" className="p-1.5 rounded-lg text-slate-400 hover:bg-white/5">
                  <Pencil size={13} />
                </button>
                <button onClick={() => duplicate(wf)} title="Duplicate" className="p-1.5 rounded-lg text-slate-400 hover:bg-white/5">
                  <Copy size={13} />
                </button>
                <button onClick={() => remove(wf)} title="Delete" className="p-1.5 rounded-lg text-slate-400 hover:text-red-400 hover:bg-white/5">
                  <Trash2 size={13} />
                </button>
              </div>
            </div>
            <p className="text-[10px] text-slate-600 mt-1 ml-5">
              {TRIGGER_LABELS[wf.trigger_type] || wf.trigger_type} · {(wf.steps || []).length} step{(wf.steps || []).length === 1 ? '' : 's'}
              {wf.description ? ` · ${wf.description}` : ''}
            </p>
            {expandedId === wf.id && (
              <div className="mt-2 ml-5 pt-2 border-t border-white/10">
                <RunHistory workflowId={wf.id} />
              </div>
            )}
          </Card>
        ))}
      </div>
    </div>
  )
}

/** Dashboard sub-tab: aggregate stats + recent/failed/running runs across
 * every workflow for this repository, straight off GET /workflows/dashboard/summary. */
function DashboardTab({ repoId }) {
  const toast = useToast()
  const [dashboard, setDashboard] = useState(null)
  const [notifications, setNotifications] = useState(null)
  const [loading, setLoading] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [dash, notifs] = await Promise.all([
        repositoryService.getWorkflowDashboard(repoId),
        repositoryService.getWorkflowNotifications(repoId, 10),
      ])
      setDashboard(dash)
      setNotifications(notifs)
    } catch (err) {
      toast.error(err.message || 'Failed to load workflow dashboard')
    } finally {
      setLoading(false)
    }
  }, [repoId, toast])

  useEffect(() => { load() }, [load])

  if (loading && !dashboard) return <LoadingState label="Loading workflow dashboard..." />
  if (!dashboard) return null
  if (dashboard.total_workflows === 0) {
    return (
      <EmptyState
        icon={LayoutDashboard}
        title="No workflows yet"
        description="Create a workflow in the Workflows tab to see execution stats here."
      />
    )
  }

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 md:grid-cols-5 gap-2.5">
        <StatCard label="Workflows" value={dashboard.total_workflows} />
        <StatCard label="Active" value={dashboard.active_workflows} accent="text-emerald-300" />
        <StatCard label="Running now" value={dashboard.running_runs} accent="text-cyan-300" />
        <StatCard label="Failed (24h)" value={dashboard.failed_runs_24h} accent={dashboard.failed_runs_24h > 0 ? 'text-red-300' : undefined} />
        <StatCard label="Success rate" value={`${dashboard.success_rate_pct}%`} accent="text-violet-300" />
      </div>

      {dashboard.running_workflows.length > 0 && (
        <Card className="p-4">
          <p className="text-[10px] text-slate-500 uppercase tracking-wide mb-2 flex items-center gap-1.5">
            <Clock size={11} /> Currently running
          </p>
          <div className="space-y-1.5">
            {dashboard.running_workflows.map((r) => (
              <div key={r.id} className="flex items-center justify-between text-[11px] p-2 rounded-lg border border-white/10 bg-white/[0.02]">
                <span className="text-slate-400">{TRIGGER_LABELS[r.trigger_type] || r.trigger_type}</span>
                <StatusBadge status={r.status} />
              </div>
            ))}
          </div>
        </Card>
      )}

      {dashboard.failed_workflows.length > 0 && (
        <Card className="p-4">
          <p className="text-[10px] text-slate-500 uppercase tracking-wide mb-2 flex items-center gap-1.5">
            <AlertTriangle size={11} /> Failed in the last 24h
          </p>
          <div className="space-y-1.5">
            {dashboard.failed_workflows.map((r) => (
              <div key={r.id} className="flex items-center justify-between text-[11px] p-2 rounded-lg border border-white/10 bg-white/[0.02]">
                <span className="text-slate-400">{r.error || 'Run failed'}</span>
                <span className="text-[10px] text-slate-600">{new Date(r.created_at).toLocaleString()}</span>
              </div>
            ))}
          </div>
        </Card>
      )}

      <Card className="p-4">
        <p className="text-[10px] text-slate-500 uppercase tracking-wide mb-2">Execution timeline</p>
        <div className="space-y-1.5 max-h-72 overflow-auto">
          {dashboard.recent_runs.map((r) => (
            <div key={r.id} className="flex items-center justify-between text-[11px] p-2 rounded-lg border border-white/10 bg-white/[0.02]">
              <span className="text-slate-400">{TRIGGER_LABELS[r.trigger_type] || r.trigger_type}</span>
              <span className="flex items-center gap-2">
                <span className="text-[10px] text-slate-600">{new Date(r.created_at).toLocaleString()}</span>
                <StatusBadge status={r.status} />
              </span>
            </div>
          ))}
        </div>
      </Card>

      {notifications && notifications.length > 0 && (
        <Card className="p-4">
          <p className="text-[10px] text-slate-500 uppercase tracking-wide mb-2 flex items-center gap-1.5">
            <Bell size={11} /> Recent notifications
          </p>
          <div className="space-y-1.5 max-h-56 overflow-auto">
            {notifications.map((n) => (
              <div key={n.id} className="text-[11px] p-2 rounded-lg border border-white/10 bg-white/[0.02]">
                <span className="text-slate-300">{n.action.replace('workflow.', '')}</span>
                {n.details?.message && <span className="text-slate-500"> — {n.details.message}</span>}
                <span className="block text-[10px] text-slate-600 mt-0.5">{new Date(n.created_at).toLocaleString()}</span>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  )
}

export default function WorkflowsPanel({ repoId }) {
  const [innerTab, setInnerTab] = useState('dashboard')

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

      {innerTab === 'dashboard' && <DashboardTab repoId={repoId} />}
      {innerTab === 'workflows' && <WorkflowsTab repoId={repoId} />}
    </div>
  )
}
