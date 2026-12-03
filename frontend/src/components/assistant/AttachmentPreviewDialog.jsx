import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertTriangle, Download, Loader2, Search, X } from 'lucide-react'
import { downloadAttachment, downloadExtractedTable, getAttachment, getAttachmentText, searchAttachment } from '../../services/chatService'
import { formatBytes } from '../../utils/attachments'
import { useTheme } from '../../hooks/useTheme'

const PAGE = 20000

/** Shows exactly what the assistant can read from a file (its extracted text), plus warnings, search and download. */
export default function AttachmentPreviewDialog({ attachmentId, filename, onClose }) {
  const { theme } = useTheme()
  const dark = theme === 'dark'
  const [meta, setMeta] = useState(null)
  const [text, setText] = useState('')
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [query, setQuery] = useState('')
  const [hits, setHits] = useState(null)
  const [downloadError, setDownloadError] = useState(null)
  const [tableError, setTableError] = useState(null)
  const closeRef = useRef(null)
  const returnFocus = useRef(null)

  useEffect(() => {
    if (!attachmentId) return undefined
    returnFocus.current = document.activeElement
    closeRef.current?.focus()
    let cancelled = false
    setLoading(true); setError(null); setText(''); setHits(null); setQuery(''); setMeta(null)
    Promise.all([getAttachment(attachmentId), getAttachmentText(attachmentId, { offset: 0, limit: PAGE })])
      .then(([m, t]) => { if (!cancelled) { setMeta(m); setText(t.text); setTotal(t.total_chars) } })
      .catch((err) => { if (!cancelled) setError(err?.message || 'Could not load this file.') })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true; returnFocus.current?.focus?.() }
  }, [attachmentId])

  const loadMore = useCallback(async () => {
    try {
      const t = await getAttachmentText(attachmentId, { offset: text.length, limit: PAGE })
      setText((prev) => prev + t.text)
    } catch (err) { setError(err?.message || 'Could not load more.') }
  }, [attachmentId, text.length])

  async function runSearch(e) {
    e.preventDefault()
    if (!query.trim()) return
    try { setHits(await searchAttachment(attachmentId, query.trim())) } catch (err) { setError(err?.message || 'Search failed.') }
  }

  async function exportTable(index) {
    setTableError(null)
    try { await downloadExtractedTable(attachmentId, index) }
    catch (err) { setTableError(err?.message || 'Table export failed.') }
  }

  async function download() {
    setDownloadError(null)
    try { await downloadAttachment(attachmentId, meta?.filename || filename) } catch (err) { setDownloadError(err?.message || 'Download failed.') }
  }

  if (!attachmentId) return null
  const isImage = meta?.kind === 'image'
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onKeyDown={(e) => e.key === 'Escape' && onClose()}>
      <div className="absolute inset-0 bg-black/60" onClick={onClose} aria-hidden="true" />
      <div role="dialog" aria-modal="true" aria-labelledby="attachment-title"
        className={`relative flex max-h-[88vh] w-full max-w-3xl flex-col rounded-2xl border p-5 shadow-2xl ${dark ? 'border-white/10 bg-[#111a2e] text-slate-100' : 'border-slate-200 bg-white text-slate-900'}`}>
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id="attachment-title" className="truncate text-lg font-semibold">{meta?.filename || filename}</h2>
            {meta && (
              <p className="text-xs text-slate-500">
                {meta.kind} · {formatBytes(meta.size_bytes)} · {meta.meta?.quality || 'processing status unavailable'}{meta.meta?.extraction_method ? ` · ${meta.meta.extraction_method}` : ''}{Number.isFinite(meta.meta?.processing_seconds) ? ` · ${meta.meta.processing_seconds}s` : ''}
                {meta.page_count ? ` · ${meta.page_count} ${meta.kind === 'pptx' ? 'slides' : 'pages'}` : ''}
                {!isImage ? ` · ${meta.text_chars.toLocaleString()} characters readable by the assistant` : ''}
              </p>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <button type="button" onClick={download} disabled={!meta} className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 px-2.5 py-1.5 text-xs hover:bg-slate-500/15 disabled:opacity-40">
              <Download size={14} aria-hidden="true" /> Download
            </button>
            <button ref={closeRef} type="button" onClick={onClose} aria-label="Close file preview" className="rounded-lg p-1.5 hover:bg-slate-500/20"><X size={18} aria-hidden="true" /></button>
          </div>
        </div>
        {downloadError && <p role="alert" className="mt-2 text-sm text-red-400">{downloadError}</p>}
        {error && <p role="alert" className="mt-3 text-sm text-red-400">{error}</p>}
        {loading && <p role="status" className="mt-4 flex items-center text-sm text-slate-500"><Loader2 size={14} className="mr-2 animate-spin" aria-hidden="true" />Loading…</p>}

        {meta?.meta?.ocr_used && <p className="mt-2 text-xs text-cyan-500" role="status">OCR extracted text · confidence {meta.meta.ocr_confidence == null ? 'not reported' : `${Math.round(meta.meta.ocr_confidence * 100)}%`}</p>}
        {meta?.meta?.ocr_pages?.length > 0 && <p className="mt-1 text-xs text-cyan-500">OCR pages: {meta.meta.ocr_pages.join(', ')}</p>}
        {meta && meta.warnings?.length > 0 && (
          <ul className="mt-3 space-y-1 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2 text-xs text-amber-300" aria-label="Warnings">
            {meta.warnings.map((w, i) => <li key={i} className="flex gap-1.5"><AlertTriangle size={12} className="mt-0.5 shrink-0" aria-hidden="true" />{w}</li>)}
          </ul>
        )}

        {meta?.meta?.tables?.length > 0 && (
          <section className="mt-3 max-h-52 overflow-auto rounded-lg border border-white/10 p-2" aria-label="Extracted tables">
            {tableError && <p role="alert" className="mb-2 text-xs text-red-400">{tableError}</p>}
            <h3 className="mb-2 text-sm font-semibold">Extracted tables ({meta.meta.tables.length})</h3>
            {meta.meta.tables.map((table, index) => (
              <div key={`${table.page}-${table.table}-${index}`} className="mb-3">
                <div className="mb-1 flex items-center justify-between gap-2 text-xs"><span>Page {table.page} · Table {table.table}</span><button type="button" onClick={() => exportTable(index)} className="underline">Export CSV</button></div>
                <table className="w-full border-collapse text-xs"><tbody>{(table.rows || []).slice(0, 30).map((row, ri) => <tr key={ri}>{row.map((cell, ci) => <td key={ci} className="border border-white/10 px-2 py-1">{cell}</td>)}</tr>)}</tbody></table>
                {table.rows?.length > 30 && <p className="mt-1 text-slate-500">Preview limited to 30 rows.</p>}
                {table.quality && <p className="mt-1 text-amber-500">{table.quality}</p>}
              </div>
            ))}
          </section>
        )}
        {meta && (!isImage || meta.text_chars > 0) && (
          <>
            <form onSubmit={runSearch} className="mt-3 flex gap-2">
              <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search inside this file" aria-label="Search inside this file" maxLength={200}
                className={`min-w-0 flex-1 rounded-lg border bg-transparent px-2 py-1.5 text-sm outline-none focus:border-cyan-500/60 ${dark ? 'border-white/15' : 'border-slate-300'}`} />
              <button type="submit" disabled={!query.trim()} className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-700 px-3 py-1.5 text-sm text-white disabled:opacity-40"><Search size={14} aria-hidden="true" />Search</button>
            </form>
            {hits && (
              <div className="mt-2 max-h-40 overflow-y-auto rounded-lg border border-white/10 p-2 text-sm" role="region" aria-label="Search results">
                {hits.length === 0 && <p className="text-slate-500">No matches.</p>}
                <ul className="space-y-2">
                  {hits.map((h, i) => (
                    <li key={i}>
                      <span className="text-xs font-semibold text-cyan-400">{[h.label, h.start_line != null ? `lines ${h.start_line}–${h.end_line}` : null].filter(Boolean).join(', ') || 'match'}</span>
                      <p className="text-slate-400">{h.snippet}</p>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <pre tabIndex={0} aria-label="Extracted text" className="mt-3 min-h-0 flex-1 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-white/10 bg-black/20 p-3 text-xs leading-relaxed">{text}</pre>
            {text.length < total && (
              <button type="button" onClick={loadMore} className="mt-2 self-start rounded-lg border border-white/15 px-3 py-1.5 text-xs hover:bg-slate-500/15">
                Load more ({(total - text.length).toLocaleString()} characters left)
              </button>
            )}
          </>
        )}
        {isImage && <p className="mt-4 text-sm text-slate-500">Image OCR text is shown above when recognized. Raw image pixels are sent only when server image-transmission opt-in and organization external-AI consent are both enabled.</p>}
      </div>
    </div>
  )
}
