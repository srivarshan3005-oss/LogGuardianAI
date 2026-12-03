import { useEffect, useState } from 'react'
import { AlertTriangle, FileCode2, FolderGit2, Play, ShieldCheck } from 'lucide-react'
import apiClient from '../api/apiClient'

export default function CodingProjectsPage() {
  const [projects, setProjects] = useState([])
  const [selected, setSelected] = useState(null)
  const [analysis, setAnalysis] = useState(null)
  const [findings, setFindings] = useState([])
  const [checks, setChecks] = useState({ docker: 'unknown', checks: [] })
  const [output, setOutput] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [file, setFile] = useState(null)
  async function refresh() {
    try { const { data } = await apiClient.get('/coding/projects'); setProjects(data) }
    catch (e) { setError(e.response?.data?.detail || 'Could not load projects') }
  }
  useEffect(() => { refresh() }, [])
  async function selectProject(p) {
    setSelected(p); setOutput(null); setBusy(true)
    try {
      const [a, f, c] = await Promise.all([
        apiClient.get(`/coding/projects/${p.id}/analysis`), apiClient.get(`/coding/projects/${p.id}/findings`),
        apiClient.get(`/coding/projects/${p.id}/checks`),
      ])
      setAnalysis(a.data); setFindings(f.data); setChecks(c.data)
    } catch (e) { setError(e.response?.data?.detail || 'Could not load project details') }
    finally { setBusy(false) }
  }
  async function upload(event) {
    event.preventDefault(); if (!file) return
    setBusy(true); setError('')
    try {
      const form = new FormData(); form.append('file', file)
      await apiClient.post('/coding/projects/import', form, { headers: { 'Content-Type': 'multipart/form-data' } })
      setFile(null); await refresh()
    } catch (e) { setError(e.response?.data?.detail || 'Project import failed') }
    finally { setBusy(false) }
  }
  async function runCheck(id) {
    setBusy(true); setOutput(null)
    try { setOutput((await apiClient.post(`/coding/projects/${selected.id}/execute`, { command_id: id })).data) }
    catch (e) { setOutput({ status: 'failed', stderr: e.response?.data?.detail || 'Execution failed' }) }
    finally { setBusy(false) }
  }
  async function checkpoint() {
    setBusy(true)
    try { await apiClient.post(`/coding/projects/${selected.id}/checkpoints`); setOutput({ status: 'completed', stdout: 'Checkpoint created.' }) }
    catch (e) { setError(e.response?.data?.detail || 'Checkpoint failed') }
    finally { setBusy(false) }
  }
  return (
    <div className="space-y-6 p-6">
      <header><h1 className="text-2xl font-bold">Coding projects</h1><p className="text-sm text-slate-400 mt-1">Import, inspect and run approved checks in isolated Docker sandboxes.</p></header>
      {error && <div role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 p-3 text-red-300">{error}</div>}
      <form onSubmit={upload} className="flex flex-wrap items-center gap-3 rounded-xl border border-white/10 p-4">
        <label className="text-sm font-medium" htmlFor="project-zip">Import project ZIP</label>
        <input id="project-zip" type="file" accept=".zip,application/zip" onChange={e => setFile(e.target.files?.[0] || null)} className="text-sm" />
        <button disabled={!file || busy} className="rounded-lg bg-cyan-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">Import project</button>
      </form>
      <div className="grid gap-5 lg:grid-cols-[280px_1fr]">
        <section className="rounded-xl border border-white/10 p-4">
          <h2 className="mb-3 flex items-center gap-2 font-semibold"><FolderGit2 size={17}/> Projects</h2>
          {projects.length === 0 && <p className="text-sm text-slate-500">No imported projects yet.</p>}
          <div className="space-y-2">{projects.map(p => <button key={p.id} onClick={() => selectProject(p)} className={`w-full rounded-lg p-3 text-left text-sm ${selected?.id === p.id ? 'bg-cyan-500/15 text-cyan-200' : 'bg-white/5 hover:bg-white/10'}`}>{p.name}<span className="block text-xs text-slate-500">Version {p.current_version}</span></button>)}</div>
        </section>
        <section className="min-w-0 space-y-4">
          {!selected && <div className="rounded-xl border border-dashed border-white/20 p-10 text-center text-slate-400"><FileCode2 className="mx-auto mb-2"/>Select a project to inspect its architecture and checks.</div>}
          {selected && <>
            <div className="rounded-xl border border-white/10 p-4">
              <h2 className="text-lg font-semibold">{selected.name}</h2>
              <div className="mt-3 flex flex-wrap gap-2">{Object.entries(analysis?.languages || {}).map(([k,v]) => <span key={k} className="rounded-full bg-white/10 px-3 py-1 text-xs">{k}: {v} files</span>)}</div>
              <p className="mt-3 text-sm text-slate-400">{analysis?.file_count || 0} indexed files · {analysis?.manifests?.length || 0} dependency manifests · {analysis?.tests?.length || 0} test paths</p>
            </div>
            <div className="rounded-xl border border-white/10 p-4">
              <h3 className="font-semibold">Secure test console</h3>
              <p className={`mt-2 text-sm ${checks.docker === 'available' ? 'text-emerald-400' : 'text-amber-400'}`}>Docker: {checks.docker === 'available' ? 'Available (daemon checked at execution)' : 'NOT AVAILABLE — execution is disabled'}</p>
              <div className="mt-3 flex flex-wrap gap-2">{checks.checks?.map(c => <button key={c.id} disabled={busy || checks.docker !== 'available'} onClick={() => runCheck(c.id)} className="inline-flex items-center gap-2 rounded-lg border border-white/15 px-3 py-2 text-sm disabled:opacity-40"><Play size={14}/>{c.label}</button>)}</div>
              <button onClick={checkpoint} disabled={busy} className="mt-3 rounded-lg border border-white/15 px-3 py-2 text-sm disabled:opacity-40"><ShieldCheck size={14} className="mr-2 inline"/>Create checkpoint</button>
              {output && <pre aria-live="polite" className="mt-4 max-h-64 overflow-auto whitespace-pre-wrap rounded-lg bg-black/30 p-3 text-xs">{JSON.stringify(output, null, 2)}</pre>}
            </div>
            <div className="rounded-xl border border-white/10 p-4">
              <h3 className="mb-3 flex items-center gap-2 font-semibold"><AlertTriangle size={16}/> Findings ({findings.length})</h3>
              {findings.length === 0 ? <p className="text-sm text-slate-500">No confirmed static findings detected.</p> : findings.map(f => <div key={f.id} className="border-t border-white/10 py-3"><div className="flex items-center gap-2 text-sm font-medium">{f.severity} · {f.category} · {f.file_path}{f.line_number ? `:${f.line_number}` : ''}</div><p className="mt-1 text-sm text-slate-400">{f.description}: {f.root_cause}</p><p className="mt-1 text-xs text-slate-500">{f.evidence}</p></div>)}
            </div>
            <div className="rounded-xl border border-white/10 p-4"><h3 className="font-semibold">Analysis coverage</h3><p className="mt-2 text-sm text-slate-400">Runnable checks are limited to detected ecosystems and are executed only inside Docker. Language detection does not imply an available toolchain. GitHub write actions and AI-generated patch workflow are not enabled in this initial integration.</p></div>
          </>}
        </section>
      </div>
    </div>
  )
}
