import { useCallback, useEffect, useState } from 'react'
import api from '../api/api'

export default function AgentToolsPage() {
  const [tools, setTools] = useState([])
  const [principals, setPrincipals] = useState([])
  const [approvals, setApprovals] = useState([])
  const [audit, setAudit] = useState([])
  const [pluginId, setPluginId] = useState('')
  const [toolName, setToolName] = useState('')
  const [principalName, setPrincipalName] = useState('LogGuardian agent')
  const [issuedToken, setIssuedToken] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      const [t, a, p, au] = await Promise.all([
        api.get('/api/v1/agent-tools/registrations'),
        api.get('/api/v1/agent-tools/approvals?status=pending'),
        api.get('/api/v1/agent-tools/principals'),
        api.get('/api/v1/agent-tools/audit?limit=50'),
      ])
      setTools(t.data.tools || [])
      setApprovals(a.data.approvals || [])
      setPrincipals(p.data.principals || [])
      setAudit(au.data.events || [])
      setError('')
    } catch (e) { setError(e.response?.data?.detail || 'Unable to load Agent Tools.') }
  }, [])
  useEffect(() => { load() }, [load])

  const register = async (e) => {
    e.preventDefault(); setBusy(true); setError('')
    try {
      await api.post('/api/v1/agent-tools/registrations', { plugin_id: pluginId, tool_name: toolName })
      setPluginId(''); setToolName(''); await load()
    } catch (e) { setError(e.response?.data?.detail || 'Registration failed.') }
    finally { setBusy(false) }
  }
  const issue = async () => {
    setBusy(true); setError('')
    try {
      const r = await api.post('/api/v1/agent-tools/principals', { name: principalName })
      setIssuedToken(r.data.token)
    } catch (e) { setError(e.response?.data?.detail || 'Principal creation failed.') }
    finally { setBusy(false) }
  }
  const decide = async (id, decision) => {
    setBusy(true); setError('')
    try { await api.post(`/api/v1/agent-tools/approvals/${id}/decision`, { decision }); await load() }
    catch (e) { setError(e.response?.data?.detail || 'Approval decision failed.') }
    finally { setBusy(false) }
  }
  const suspendPrincipal = async (id) => {
    setBusy(true)
    try { await api.post(`/api/v1/agent-tools/principals/${id}/suspend`); await load() }
    catch (e) { setError(e.response?.data?.detail || 'Principal suspension failed.') }
    finally { setBusy(false) }
  }
  const suspend = async (id) => {
    setBusy(true)
    try { await api.post(`/api/v1/agent-tools/registrations/${id}/suspend`); await load() }
    catch (e) { setError(e.response?.data?.detail || 'Suspension failed.') }
    finally { setBusy(false) }
  }

  return <div className="mx-auto max-w-5xl space-y-6 p-6">
    <header><h1 className="text-2xl font-bold">Agent Tools</h1>
      <p className="mt-1 text-sm text-slate-500">Opt-in plugin tool access. Every agent-initiated action requires human administrator approval.</p></header>
    {error && <div role="alert" className="rounded-lg border border-red-500/60 bg-red-500/10 p-3 text-red-300">{error}</div>}
    <section className="rounded-xl border p-5">
      <h2 className="mb-3 text-lg font-semibold">Register an installed plugin tool</h2>
      <form onSubmit={register} className="grid gap-3 md:grid-cols-3">
        <input aria-label="Plugin ID" required value={pluginId} onChange={e=>setPluginId(e.target.value)} placeholder="plugin-id" className="rounded border p-2"/>
        <input aria-label="Tool name" required value={toolName} onChange={e=>setToolName(e.target.value)} placeholder="tool_name" className="rounded border p-2"/>
        <button disabled={busy} className="rounded bg-indigo-600 px-4 py-2 text-white disabled:opacity-50">Register tool</button>
      </form>
      <div className="mt-4 space-y-2">{tools.map(t=><div key={t.id} className="flex flex-wrap items-center justify-between gap-2 rounded border p-3">
        <span><strong>{t.plugin_id}</strong> / {t.tool_name} <span className="text-xs text-slate-500">({t.enabled?'enabled':'suspended'})</span></span>
        {t.enabled && <button disabled={busy} onClick={()=>suspend(t.id)} className="rounded border px-3 py-1 text-sm">Suspend</button>}
      </div>)}</div>
    </section>
    <section className="rounded-xl border p-5">
      <h2 className="text-lg font-semibold">Agent principal</h2>
      <p className="my-2 text-sm text-slate-500">Create a server-side credential. It is displayed once; do not put it in source code or prompts.</p>
      <div className="flex flex-wrap gap-2"><input aria-label="Principal name" value={principalName} onChange={e=>setPrincipalName(e.target.value)} className="rounded border p-2"/>
        <button disabled={busy} onClick={issue} className="rounded bg-indigo-600 px-4 py-2 text-white">Issue principal</button></div>
      <div className="mt-4 space-y-2">{principals.map(p=><div key={p.id} className="flex flex-wrap items-center justify-between gap-2 rounded border p-3">
        <span><strong>{p.name}</strong> <span className="text-xs text-slate-500">({p.status})</span></span>
        {p.status==='active' && <button disabled={busy} onClick={()=>suspendPrincipal(p.id)} className="rounded border px-3 py-1 text-sm">Suspend principal</button>}
      </div>)}</div>
      {issuedToken && <div className="mt-3 rounded border border-amber-400 p-3"><p className="text-sm font-medium">Copy this credential now. It will not be shown again.</p><code className="mt-2 block break-all text-xs">{issuedToken}</code><button className="mt-2 rounded border px-3 py-1 text-sm" onClick={()=>navigator.clipboard.writeText(issuedToken)}>Copy token</button></div>}
    </section>
    <section className="rounded-xl border p-5">
      <h2 className="mb-3 text-lg font-semibold">Pending human approvals ({approvals.length})</h2>
      {approvals.length===0 && <p className="text-sm text-slate-500">No pending approvals.</p>}
      <div className="space-y-4">{approvals.map(a=><article key={a.id} className="rounded-lg border p-4">
        <div className="flex flex-wrap justify-between gap-2"><div><strong>{a.plugin_id}</strong> / {a.tool_name}<p className="text-xs text-slate-500">Expires {new Date(a.expires_at).toLocaleString()}</p></div><span className="text-xs">{a.id}</span></div>
        <p className="mt-3 text-sm font-semibold">Exact canonical input</p>
        <pre className="mt-1 max-h-56 overflow-auto rounded bg-slate-100 p-3 text-xs text-slate-900">{a.canonical_input || JSON.stringify(a.input)}</pre>
        <p className="mt-2 break-all text-xs text-slate-500">SHA-256: {a.input_sha256}</p>
        <div className="mt-3 flex gap-2"><button disabled={busy} onClick={()=>decide(a.id,'approved')} className="rounded bg-emerald-700 px-3 py-2 text-white">Approve</button>
          <button disabled={busy} onClick={()=>decide(a.id,'denied')} className="rounded border px-3 py-2">Reject</button></div>
      </article>)}</div>
    </section>
    <section className="rounded-xl border p-5">
      <h2 className="mb-3 text-lg font-semibold">Agent gateway audit</h2>
      <div className="space-y-2">{audit.map(e=><div key={e.id} className="flex flex-wrap justify-between gap-2 border-b py-2 text-sm">
        <span><strong>{e.action}</strong> · {e.plugin_id || 'gateway'} {e.tool_name ? `/ ${e.tool_name}` : ''}</span>
        <span className="text-xs text-slate-500">{e.created_at ? new Date(e.created_at).toLocaleString() : ''}</span>
      </div>)}</div>
    </section>
    <button onClick={load} className="rounded border px-4 py-2">Refresh</button>
  </div>
}
