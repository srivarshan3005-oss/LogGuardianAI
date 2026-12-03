import { useState } from 'react'
import { BarChart3 } from 'lucide-react'
import api from '../api/api'
import Card from '../components/Card'
import EmptyState from '../components/EmptyState'
import ErrorState from '../components/ErrorState'
import LoadingState from '../components/LoadingState'
import MarkdownContent from '../components/assistant/MarkdownContent'

const fmt = (v) => (typeof v === 'number' ? Number(v.toPrecision(6)).toString() : String(v ?? ''))

function Histogram({ chart }) {
  const max = Math.max(...chart.bins.map((b) => b.count), 1)
  return (
    <figure aria-label={`Histogram of ${chart.column}`}>
      <figcaption className="text-slate-300 text-sm mb-2">{chart.column}</figcaption>
      {chart.bins.map((b, i) => (
        <div key={i} className="flex items-center gap-2 text-xs text-slate-400">
          <span className="w-40 shrink-0 text-right">{fmt(b.start)} – {fmt(b.end)}</span>
          <div className="h-3 bg-cyan-500/70 rounded" style={{ width: `${(b.count / max) * 100}%`, minWidth: b.count ? 2 : 0 }} />
          <span>{b.count}</span>
        </div>
      ))}
    </figure>
  )
}

function BarChart({ chart }) {
  const max = Math.max(...chart.categories.map((b) => b.count), 1)
  return (
    <figure aria-label={`Counts of ${chart.column}`}>
      <figcaption className="text-slate-300 text-sm mb-2">{chart.column}</figcaption>
      {chart.categories.map((b) => (
        <div key={b.label} className="flex items-center gap-2 text-xs text-slate-400">
          <span className="w-40 shrink-0 text-right truncate">{b.label}</span>
          <div className="h-3 bg-emerald-500/70 rounded" style={{ width: `${(b.count / max) * 100}%` }} />
          <span>{b.count}</span>
        </div>
      ))}
    </figure>
  )
}


function AiExplanation({ file }) {
  const [question, setQuestion] = useState('')
  const [samples, setSamples] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [out, setOut] = useState(null)

  async function explain() {
    setBusy(true); setError(''); setOut(null)
    try {
      const f = new FormData()
      f.append('file', file)
      if (question.trim()) f.append('question', question.trim())
      f.append('include_value_samples', String(samples))
      const { data } = await api.post('/v1/data-analysis/interpret', f, { timeout: 240000 })
      setOut(data.interpretation)
    } catch (err) {
      setError(err?.response?.data?.detail || 'The explanation request failed.')
    } finally { setBusy(false) }
  }

  const g = out?.grounding
  return (
    <Card className="p-4 space-y-3">
      <h2 className="text-slate-100 font-semibold">Explain with AI (optional)</h2>
      <p className="text-slate-400 text-xs">
        A model writes a plain-language explanation of the results above. It receives only column names and computed
        statistics, never your rows. It cannot change the numbers, and every figure it quotes is checked against them.
        Uses your configured provider (a local model such as Ollama keeps everything on this machine).
      </p>
      <div className="flex flex-wrap items-end gap-3">
        <div className="grow min-w-[16rem]">
          <label htmlFor="ai-question" className="block text-slate-300 text-sm mb-1">Question (optional)</label>
          <input id="ai-question" value={question} maxLength={500} onChange={(e) => setQuestion(e.target.value)}
            className="w-full rounded border border-slate-600 bg-slate-900 px-2 py-1 text-slate-100" placeholder="e.g. Which columns need cleaning first?" />
        </div>
        <label className="flex items-center gap-2 text-sm text-slate-300">
          <input type="checkbox" checked={samples} onChange={(e) => setSamples(e.target.checked)} />
          Also send example category values
        </label>
        <button type="button" onClick={explain} disabled={busy} className="px-3 py-1.5 rounded bg-indigo-600 text-white disabled:opacity-50">
          {busy ? 'Explaining…' : 'Explain results'}
        </button>
      </div>
      {busy && <LoadingState label="Asking the model…" />}
      {error && <ErrorState message={error} />}
      {out && !out.available && (
        <p role="status" className="text-amber-300 text-sm">AI explanation unavailable: {out.reason} The analysis above is unaffected.</p>
      )}
      {out?.available && (
        <div className="space-y-2">
          <p className="text-xs text-slate-400">
            {out.provider} · {out.model} · {out.external ? 'external provider' : 'local model'}
            {out.sent_value_samples ? ' · example values were sent' : ' · no row values sent'}
          </p>
          {g && !g.all_figures_traceable && (
            <p role="alert" className="rounded border border-amber-500/60 bg-amber-500/10 p-2 text-amber-200 text-sm">
              Check these figures: the explanation mentions {g.unverified_figures.join(', ')}, which do not appear in the computed results.
              Treat them as unverified.
            </p>
          )}
          {g?.all_figures_traceable && g.figures_checked > 0 && (
            <p className="text-xs text-emerald-400">All {g.figures_checked} figures in this explanation match the computed results.</p>
          )}
          <div className="text-slate-200"><MarkdownContent text={out.text} /></div>
          <p className="text-xs text-slate-500">{out.disclaimer}</p>
        </div>
      )}
    </Card>
  )
}

export default function DataAnalysisPage() {
  const [result, setResult] = useState(null)
  const [file, setFile] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const form = () => { const f = new FormData(); f.append('file', file); return f }

  async function analyze(e) {
    e.preventDefault()
    if (!file) return
    setLoading(true); setError(''); setResult(null)
    try {
      const { data } = await api.post('/v1/data-analysis/analyze', form())
      setResult(data)
    } catch (err) {
      setError(err?.response?.data?.detail || 'Analysis failed.')
    } finally { setLoading(false) }
  }

  async function exportProfile() {
    try {
      const { data } = await api.post('/v1/data-analysis/export-profile', form(), { responseType: 'blob' })
      const url = URL.createObjectURL(data)
      const a = document.createElement('a'); a.href = url; a.download = 'column-profile.csv'; a.click()
      URL.revokeObjectURL(url)
    } catch { setError('Export failed.') }
  }

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold text-slate-100">Data analysis</h1>
      <Card className="p-4">
        <form onSubmit={analyze} className="flex flex-wrap items-center gap-3">
          <label htmlFor="data-file" className="text-slate-300 text-sm">CSV, TSV or XLSX file (max 10 MB, 100,000 rows)</label>
          <input id="data-file" type="file" accept=".csv,.tsv,.txt,.xlsx" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          <button type="submit" disabled={!file || loading} className="px-3 py-1.5 rounded bg-cyan-700 text-white disabled:opacity-50">Analyse</button>
        </form>
        <p className="text-slate-500 text-xs mt-2">Files are analysed in memory and are not stored. Results are computed from your data; no AI model produces the numbers.</p>
      </Card>

      {loading && <LoadingState label="Analysing..." />}
      {error && <ErrorState message={error} />}
      {!loading && !error && !result && <EmptyState icon={BarChart3} title="No data analysed yet" description="Upload a table to see statistics, data-quality findings and charts." />}

      {result && (
        <>
          <Card className="p-4">
            <p className="text-slate-200"><strong>{result.filename}</strong> — {result.rows} rows, {result.columns_count} columns, {result.duplicate_rows} duplicate rows</p>
            {result.warnings.map((w) => <p key={w} role="note" className="text-amber-400 text-sm">{w}</p>)}
            <button onClick={exportProfile} className="mt-2 px-3 py-1 rounded border border-slate-600 text-slate-200 text-sm">Export column profile (CSV)</button>
          </Card>

          <AiExplanation file={file} />

          {result.findings.length > 0 && (
            <Card className="p-4"><h2 className="text-slate-100 font-semibold mb-2">Data-quality findings</h2>
              <ul className="space-y-1 text-sm">{result.findings.map((f, i) => (
                <li key={i} className={f.severity === 'warning' ? 'text-amber-300' : 'text-slate-300'}>{f.message}</li>))}</ul></Card>
          )}

          <Card className="p-4 overflow-x-auto"><h2 className="text-slate-100 font-semibold mb-2">Columns</h2>
            <table className="w-full text-sm text-left text-slate-300">
              <thead><tr><th scope="col">Name</th><th scope="col">Type</th><th scope="col">Missing</th><th scope="col">Unique</th><th scope="col">Min</th><th scope="col">Mean</th><th scope="col">Median</th><th scope="col">Max</th></tr></thead>
              <tbody>{result.columns.map((c) => (
                <tr key={c.name}><th scope="row">{c.name}</th><td>{c.type}</td><td>{c.missing} ({c.missing_pct}%)</td><td>{c.unique}</td>
                  <td>{c.type === 'numeric' || c.type === 'date' ? fmt(c.stats.min) : ''}</td><td>{c.type === 'numeric' ? fmt(c.stats.mean) : ''}</td>
                  <td>{c.type === 'numeric' ? fmt(c.stats.median) : ''}</td><td>{c.type === 'numeric' || c.type === 'date' ? fmt(c.stats.max) : ''}</td></tr>))}</tbody>
            </table></Card>

          {result.correlations.length > 0 && (
            <Card className="p-4"><h2 className="text-slate-100 font-semibold mb-2">Strongest correlations (Pearson r)</h2>
              <ul className="text-sm text-slate-300">{result.correlations.slice(0, 8).map((c) => (
                <li key={`${c.x}-${c.y}`}>{c.x} ↔ {c.y}: {c.pearson_r} (n={c.n})</li>))}</ul></Card>
          )}

          {result.charts.length > 0 && (
            <Card className="p-4 space-y-4"><h2 className="text-slate-100 font-semibold">Charts</h2>
              {result.charts.map((c, i) => c.type === 'histogram' ? <Histogram key={i} chart={c} /> : <BarChart key={i} chart={c} />)}</Card>
          )}
        </>
      )}
    </div>
  )
}
