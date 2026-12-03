import { useEffect, useState } from 'react'
import { Globe } from 'lucide-react'
import api from '../api/api'
import Card from '../components/Card'
import ErrorState from '../components/ErrorState'

const THEMES = ['light', 'dark', 'ocean']
const newSection = () => ({ heading: '', body: '' })

export default function WebsiteBuilderPage() {
  const [siteTitle, setSiteTitle] = useState('')
  const [tagline, setTagline] = useState('')
  const [theme, setTheme] = useState('light')
  const [pages, setPages] = useState([{ slug: 'home', title: 'Home', sections: [newSection()] }])
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [caps, setCaps] = useState(null)
  const [prompt, setPrompt] = useState('')
  const [drafting, setDrafting] = useState(false)
  const [draftInfo, setDraftInfo] = useState(null)
  const [building, setBuilding] = useState(false)
  const [built, setBuilt] = useState(null)

  useEffect(() => {
    let alive = true
    Promise.resolve(api.get?.('/v1/website-builder/capabilities')).then((r) => { if (alive && r?.data) setCaps(r.data) }).catch(() => {})
    return () => { alive = false }
  }, [])

  const spec = () => ({ site_title: siteTitle, tagline, theme, pages })
  const patchPage = (i, patch) => setPages((ps) => ps.map((p, k) => (k === i ? { ...p, ...patch } : p)))
  const patchSection = (i, j, patch) => patchPage(i, { sections: pages[i].sections.map((s, k) => (k === j ? { ...s, ...patch } : s)) })
  const detail = (err) => { const d = err?.response?.data?.detail; return typeof d === 'string' ? d : Array.isArray(d) ? d.map((x) => x.msg).join('; ') : 'Request failed.' }

  async function generate(e) {
    e.preventDefault(); setBusy(true); setError(''); setResult(null)
    try { setResult((await api.post('/v1/website-builder/generate', spec())).data) }
    catch (err) { setError(detail(err)) } finally { setBusy(false) }
  }
  async function download() {
    try {
      const { data } = await api.post('/v1/website-builder/download', spec(), { responseType: 'blob' })
      const url = URL.createObjectURL(data); const a = document.createElement('a'); a.href = url; a.download = 'site.zip'; a.click(); URL.revokeObjectURL(url)
    } catch (err) { setError(detail(err)) }
  }
  async function draftWithAi(e) {
    e.preventDefault(); setDrafting(true); setError(''); setDraftInfo(null)
    try {
      const { data } = await api.post('/v1/website-builder/draft', { prompt: prompt.trim() })
      setDraftInfo(data)
      if (data.available && data.valid) {
        const sp = data.spec
        setSiteTitle(sp.site_title); setTagline(sp.tagline || ''); setTheme(sp.theme)
        setPages(sp.pages.map((pg) => ({ ...pg, sections: pg.sections.map((sc) => ({ bullets: [], ...sc })) })))
        setResult(null); setBuilt(null)
      }
    } catch (err) { setError(detail(err)) } finally { setDrafting(false) }
  }
  async function buildVite() {
    setBuilding(true); setError(''); setBuilt(null)
    try { setBuilt((await api.post('/v1/website-builder/build', spec(), { timeout: 180000 })).data) }
    catch (err) { setError(detail(err)) } finally { setBuilding(false) }
  }
  async function downloadBuilt() {
    try {
      const { data } = await api.post('/v1/website-builder/build/download', spec(), { responseType: 'blob', timeout: 180000 })
      const url = URL.createObjectURL(data); const a = document.createElement('a'); a.href = url; a.download = 'site-vite.zip'; a.click(); URL.revokeObjectURL(url)
    } catch (err) { setError(detail(err)) }
  }
  const vite = caps?.vite_react_build
  const index = result?.files.find((f) => f.path === 'index.html')
  const css = result?.files.find((f) => f.path === 'styles.css')

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold text-slate-100 flex items-center gap-2"><Globe size={20} aria-hidden="true" /> Website builder</h1>
      <p className="text-slate-500 text-sm">Build a small site from a structured spec. You can write the spec yourself or let an AI model draft it; the model only proposes text that must pass strict validation, it never writes code. Then generate plain static files, or run a real Vite + React production build.</p>
      <Card className="p-4">
        <form onSubmit={draftWithAi} className="space-y-2" aria-label="Draft with AI">
          <label htmlFor="site-prompt" className="block text-slate-300 text-sm">Describe the site (optional AI draft)</label>
          <textarea id="site-prompt" rows={2} maxLength={1500} value={prompt} onChange={(e) => setPrompt(e.target.value)} placeholder="e.g. A three-page site for a neighbourhood bakery"
            className="block w-full bg-slate-900 border border-slate-700 rounded px-2 py-1" />
          <button type="submit" disabled={drafting || prompt.trim().length < 3} className="px-3 py-1.5 rounded bg-indigo-600 text-white disabled:opacity-50">{drafting ? 'Drafting…' : 'Draft with AI'}</button>
          {draftInfo && !draftInfo.available && <p role="note" className="text-amber-300 text-sm">AI draft unavailable: {draftInfo.reason}</p>}
          {draftInfo?.available && draftInfo.valid && <p role="note" className="text-emerald-400 text-sm">Draft loaded into the form below ({draftInfo.provider} · {draftInfo.model}). {draftInfo.note}</p>}
          {draftInfo?.available && !draftInfo.valid && <p role="note" className="text-amber-300 text-sm">The model's draft was rejected by validation, so nothing was filled in: {draftInfo.errors.join('; ')}</p>}
        </form>
      </Card>
      <form onSubmit={generate} className="space-y-3">
        <Card className="p-4 grid gap-3 md:grid-cols-3">
          <label className="text-slate-300 text-sm">Site title<input required maxLength={80} value={siteTitle} onChange={(e) => setSiteTitle(e.target.value)} className="block w-full mt-1 bg-slate-900 border border-slate-700 rounded px-2 py-1" /></label>
          <label className="text-slate-300 text-sm">Tagline<input maxLength={160} value={tagline} onChange={(e) => setTagline(e.target.value)} className="block w-full mt-1 bg-slate-900 border border-slate-700 rounded px-2 py-1" /></label>
          <label className="text-slate-300 text-sm">Theme<select value={theme} onChange={(e) => setTheme(e.target.value)} className="block w-full mt-1 bg-slate-900 border border-slate-700 rounded px-2 py-1">{THEMES.map((t) => <option key={t}>{t}</option>)}</select></label>
        </Card>
        {pages.map((p, i) => (
          <Card key={i} className="p-4 space-y-2">
            <div className="flex gap-3 flex-wrap">
              <label className="text-slate-300 text-sm">Page {i + 1} slug<input required pattern="[a-z0-9][a-z0-9-]{0,39}" value={p.slug} onChange={(e) => patchPage(i, { slug: e.target.value })} className="block mt-1 bg-slate-900 border border-slate-700 rounded px-2 py-1" /></label>
              <label className="text-slate-300 text-sm">Page {i + 1} title<input required maxLength={120} value={p.title} onChange={(e) => patchPage(i, { title: e.target.value })} className="block mt-1 bg-slate-900 border border-slate-700 rounded px-2 py-1" /></label>
              {pages.length > 1 && <button type="button" onClick={() => setPages(pages.filter((_, k) => k !== i))} className="self-end text-red-400 text-sm">Remove page {i + 1}</button>}
            </div>
            {p.sections.map((s, j) => (
              <div key={j} className="grid gap-2">
                <label className="text-slate-300 text-sm">Page {i + 1} section {j + 1} heading<input required maxLength={120} value={s.heading} onChange={(e) => patchSection(i, j, { heading: e.target.value })} className="block w-full mt-1 bg-slate-900 border border-slate-700 rounded px-2 py-1" /></label>
                <label className="text-slate-300 text-sm">Page {i + 1} section {j + 1} text<textarea maxLength={4000} rows={3} value={s.body} onChange={(e) => patchSection(i, j, { body: e.target.value })} className="block w-full mt-1 bg-slate-900 border border-slate-700 rounded px-2 py-1" /></label>
              </div>))}
            <button type="button" disabled={p.sections.length >= 12} onClick={() => patchPage(i, { sections: [...p.sections, newSection()] })} className="text-cyan-400 text-sm">Add section to page {i + 1}</button>
          </Card>))}
        <div className="flex gap-3">
          <button type="button" disabled={pages.length >= 10} onClick={() => setPages([...pages, { slug: `page-${pages.length + 1}`, title: `Page ${pages.length + 1}`, sections: [newSection()] }])} className="px-3 py-1.5 rounded border border-slate-600 text-slate-200">Add page</button>
          <button type="submit" disabled={busy} className="px-3 py-1.5 rounded bg-cyan-700 text-white disabled:opacity-50">Generate and validate</button>
          <button type="button" onClick={buildVite} disabled={building || !siteTitle || (vite && !vite.available)} className="px-3 py-1.5 rounded bg-indigo-600 text-white disabled:opacity-50">{building ? 'Building…' : 'Build with Vite + React'}</button>
        </div>
      </form>
      {vite && !vite.available && <p className="text-slate-500 text-xs">Vite build unavailable: {vite.reason}</p>}
      {vite?.available && <p className="text-slate-500 text-xs">Vite build ready (Vite {vite.vite}, React {vite.react}, Node {vite.node}{vite.network_isolation ? ', build runs without network access' : ''}).</p>}
      {error && <ErrorState message={error} />}
      {built && (
        <Card className="p-4 space-y-2">
          <p role="status" className={built.validation.valid ? 'text-emerald-400' : 'text-red-400'}>
            {built.validation.valid ? `Built and validated (${built.build.bytes} bytes in ${built.build.duration_ms} ms).` : `Build validation failed: ${built.validation.problems.join('; ')}`}
          </p>
          <ul aria-label="Built files" className="text-sm text-slate-300">{built.files.map((f) => <li key={f.path}>{f.path} — {f.bytes} bytes</li>)}</ul>
          <p className="text-xs text-slate-500">{built.method}</p>
          <button onClick={downloadBuilt} disabled={!built.validation.valid} className="px-3 py-1.5 rounded bg-emerald-700 text-white disabled:opacity-50">Download site-vite.zip</button>
        </Card>)}
      {result && (
        <Card className="p-4 space-y-3">
          <p role="status" className={result.validation.valid ? 'text-emerald-400' : 'text-red-400'}>
            {result.validation.valid ? `Validated: ${result.validation.checks.join(', ')}.` : `Validation failed: ${result.validation.problems.join('; ')}`}
          </p>
          <ul className="text-sm text-slate-300">{result.files.map((f) => <li key={f.path}>{f.path} — {f.bytes} bytes</li>)}</ul>
          {index && <iframe title="Site preview" sandbox="" srcDoc={index.content.replace('<link rel="stylesheet" href="styles.css">', `<style>${css?.content || ''}</style>`)} className="w-full h-72 bg-white rounded border border-slate-700" />}
          <button onClick={download} disabled={!result.validation.valid} className="px-3 py-1.5 rounded bg-emerald-700 text-white disabled:opacity-50">Download site.zip</button>
        </Card>)}
    </div>
  )
}
