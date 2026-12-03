import { useState, useRef, useEffect } from 'react'
import { Upload, Zap, Loader2, CheckCircle2, AlertTriangle } from 'lucide-react'
import Card from '../components/Card'
import * as logsService from '../services/logsService'
import { useToast } from '../hooks/useToast'

const MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024 // 10MB per file — keeps uploads fast and avoids opaque server timeouts

export default function UploadPage() {
  const [dragging, setDragging] = useState(false)
  const [text, setText] = useState('')
  const [progress, setProgress] = useState(0)
  const [parsing, setParsing] = useState(false)
  const [fileList, setFileList] = useState([])
  const [history, setHistory] = useState([]) // { id, label, ingested, at }
  const fileInputRef = useRef(null)
  const progressResetTimeoutRef = useRef(null)
  const toast = useToast()

  useEffect(() => {
    // Cancels the pending progress-bar reset if the user navigates away
    // mid-animation, instead of calling setProgress on an unmounted page.
    return () => {
      if (progressResetTimeoutRef.current) clearTimeout(progressResetTimeoutRef.current)
    }
  }, [])

  const handleFiles = async (files) => {
    const arr = Array.from(files || [])
    if (!arr.length) return

    const zips = arr.filter((f) => f.name.toLowerCase().endsWith('.zip'))
    const oversized = arr.filter((f) => !f.name.toLowerCase().endsWith('.zip') && f.size > MAX_FILE_SIZE_BYTES)
    const supported = arr.filter((f) => !f.name.toLowerCase().endsWith('.zip') && f.size <= MAX_FILE_SIZE_BYTES)

    zips.forEach((f) => setFileList((prev) => [...prev, { name: f.name, status: 'unsupported' }]))
    oversized.forEach((f) => setFileList((prev) => [...prev, { name: f.name, status: 'too-large' }]))
    if (oversized.length) {
      toast.error(`${oversized.length} file(s) exceed the 10MB limit and were skipped.`)
    }

    if (!supported.length) return

    setParsing(true)
    setProgress(20)
    try {
      const result = await logsService.uploadFiles(supported)
      setProgress(100)
      supported.forEach((f) => setFileList((prev) => [...prev, { name: f.name, status: 'ingested' }]))
      setHistory((prev) => [
        { id: Date.now(), label: supported.map((f) => f.name).join(', '), ingested: result.ingested, at: new Date() },
        ...prev,
      ])
      toast.success(`Ingested ${result.ingested} log entries from ${supported.length} file(s).`)
    } catch (err) {
      toast.error(err.message || 'Upload failed')
    } finally {
      setParsing(false)
      progressResetTimeoutRef.current = setTimeout(() => setProgress(0), 800)
    }
  }

  const runTextUpload = async () => {
    if (!text.trim()) return
    setParsing(true)
    setProgress(30)
    try {
      const result = await logsService.uploadText(text)
      setProgress(100)
      setHistory((prev) => [
        { id: Date.now(), label: 'Pasted log text', ingested: result.ingested, at: new Date() },
        ...prev,
      ])
      toast.success(`Ingested ${result.ingested} log entries.`)
      setText('')
    } catch (err) {
      toast.error(err.message || 'Upload failed')
    } finally {
      setParsing(false)
      progressResetTimeoutRef.current = setTimeout(() => setProgress(0), 800)
    }
  }

  const clearFiles = () => setFileList([])

  return (
    <div className="space-y-6 slide-in max-w-4xl">
      <Card className={`p-10 border-dashed text-center transition-colors ${dragging ? 'border-cyan-400/60 bg-cyan-500/5' : ''}`}>
        <div
          onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => { e.preventDefault(); setDragging(false); handleFiles(e.dataTransfer.files) }}
        >
          <div className="w-14 h-14 rounded-2xl bg-cyan-500/10 flex items-center justify-center mx-auto mb-4">
            <Upload size={26} className="text-cyan-400" />
          </div>
          <p className="text-slate-200 font-semibold mb-1">Drag and drop log files here</p>
          <p className="text-slate-500 text-sm mb-4">
            Supports multiple .log / .txt / .json files, uploaded directly to the backend — .zip is acknowledged but not extracted
          </p>
          <button
            onClick={() => fileInputRef.current?.click()}
            className="px-4 py-2 rounded-xl bg-gradient-to-r from-cyan-700 to-indigo-700 text-white text-sm font-semibold hover:opacity-90"
          >
            Browse files
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".log,.txt,.json,.zip"
            multiple
            tabIndex={-1}
            aria-label="Choose log files to upload"
            className="hidden"
            onChange={(e) => handleFiles(e.target.files)}
          />

          {parsing && (
            <div className="mt-4 max-w-sm mx-auto h-2 rounded-full bg-white/10 overflow-hidden">
              <div className="h-full bg-gradient-to-r from-cyan-400 to-indigo-500 transition-all" style={{ width: `${progress}%` }} />
            </div>
          )}

          {fileList.length > 0 && (
            <div className="mt-4 max-w-md mx-auto text-left space-y-1.5">
              {fileList.map((f, i) => (
                <div key={i} className="flex items-center justify-between text-xs px-3 py-1.5 rounded-lg bg-white/5 border border-white/10">
                  <span className="text-slate-300 truncate">{f.name}</span>
                  {f.status === 'ingested' ? (
                    <span className="text-emerald-400 flex items-center gap-1"><CheckCircle2 size={12} /> ingested</span>
                  ) : f.status === 'too-large' ? (
                    <span className="text-amber-400 flex items-center gap-1" title="Files over 10MB are skipped to keep uploads fast">
                      <AlertTriangle size={12} /> over 10MB limit
                    </span>
                  ) : (
                    <span className="text-amber-400 flex items-center gap-1" title="Extract this archive and upload the .log/.txt files directly">
                      <AlertTriangle size={12} /> archive not extracted
                    </span>
                  )}
                </div>
              ))}
              <button onClick={clearFiles} className="text-[11px] text-slate-500 hover:text-slate-300 mt-1">Clear list</button>
            </div>
          )}
        </div>
      </Card>

      <Card className="p-5">
        <p className="text-sm font-semibold text-slate-200 mb-3">Or paste log contents</p>
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={8}
          placeholder={'2026-07-26T02:14:31Z [ERROR] payment-gateway: SQLException: Deadlock found when trying to get lock\n2026-07-26T02:14:44Z [CRITICAL] order-service: Connection refused: database-primary:5432 unreachable'}
          className="w-full mono text-xs bg-black/30 border border-white/10 rounded-xl p-4 text-slate-300 placeholder:text-slate-600 focus:outline-none focus:ring-2 focus:ring-cyan-500/40"
        />
        <div className="flex gap-3 mt-4">
          <button
            onClick={runTextUpload}
            disabled={parsing || !text.trim()}
            className="px-4 py-2 rounded-xl bg-gradient-to-r from-cyan-700 to-indigo-700 text-white text-sm font-semibold disabled:opacity-40 flex items-center gap-2"
          >
            {parsing ? <Loader2 size={15} className="animate-spin" /> : <Zap size={15} />}
            {parsing ? 'Ingesting...' : 'Ingest logs'}
          </button>
        </div>
      </Card>

      {history.length > 0 && (
        <Card className="p-5">
          <p className="text-sm font-semibold text-slate-200 mb-3">Upload history (this session)</p>
          <div className="space-y-2">
            {history.map((h) => (
              <div key={h.id} className="flex items-center justify-between text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10">
                <span className="text-slate-300 truncate">{h.label}</span>
                <span className="text-slate-500">{h.ingested} entries · {h.at.toLocaleTimeString()}</span>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  )
}
