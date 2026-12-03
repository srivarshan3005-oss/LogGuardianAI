import { useState } from 'react'
import { FileText, Download, Loader2 } from 'lucide-react'
import Card from '../components/Card'
import * as reportsService from '../services/reportsService'
import { downloadBlob, printAsPdf } from '../utils/formatters'
import { useToast } from '../hooks/useToast'

export default function ReportsPage() {
  const [generating, setGenerating] = useState(false)
  const [report, setReport] = useState(null)
  const [format, setFormat] = useState('markdown')
  const [kind, setKind] = useState('incident')
  const toast = useToast()

  const generate = async () => {
    setGenerating(true)
    try {
      const md = await reportsService.getMarkdownReport(kind)
      setReport(md)
    } catch (err) {
      toast.error(err.message || 'Report generation failed')
    } finally {
      setGenerating(false)
    }
  }

  const download = async () => {
    if (!report) return
    try {
      if (format === 'pdf') return printAsPdf(report, 'LogGuardian AI Report')
      if (format === 'csv') {
        const blob = await reportsService.downloadCsvReport()
        return downloadBlob(blob, 'logguardian-incidents.csv', 'text/csv')
      }
      if (format === 'html') {
        const html = await reportsService.getHtmlReport(kind)
        return downloadBlob(html, 'logguardian-report.html', 'text/html')
      }
      return downloadBlob(report, 'logguardian-report.md', 'text/markdown')
    } catch (err) {
      toast.error(err.message || 'Export failed')
    }
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 slide-in">
      <Card className="p-5 space-y-4">
        <div>
          <p className="text-xs font-semibold text-slate-400 mb-2">Report type</p>
          <div className="space-y-2">
            {[
              { id: 'incident', label: 'Incident summary' },
              { id: 'executive', label: 'Executive summary' },
              { id: 'technical', label: 'Technical report' },
            ].map((k) => (
              <button
                key={k.id}
                onClick={() => setKind(k.id)}
                className={`w-full text-left px-3 py-2 rounded-lg text-sm border ${kind === k.id ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 text-slate-400 hover:bg-white/5'}`}
              >
                {k.label}
              </button>
            ))}
          </div>
        </div>
        <div>
          <p className="text-xs font-semibold text-slate-400 mb-2">Export format</p>
          <div className="grid grid-cols-2 gap-2">
            {['markdown', 'html', 'pdf', 'csv'].map((f) => (
              <button
                key={f}
                onClick={() => setFormat(f)}
                className={`px-2 py-1.5 rounded-lg text-xs uppercase border ${format === f ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 text-slate-400'}`}
              >
                {f}
              </button>
            ))}
          </div>
        </div>
        <button
          onClick={generate}
          className="w-full flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-r from-cyan-700 to-indigo-700 text-white text-sm font-semibold"
        >
          {generating ? <Loader2 size={15} className="animate-spin" /> : <FileText size={15} />}
          {generating ? 'Generating...' : 'Generate report'}
        </button>
        {report && (
          <button onClick={download} className="w-full flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl border border-white/15 text-slate-300 text-sm font-medium hover:bg-white/5">
            <Download size={15} /> {format === 'pdf' ? 'Print / save as PDF' : `Download ${format}`}
          </button>
        )}
      </Card>

      <Card className="p-6 lg:col-span-2">
        <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-3">Preview</p>
        {!report && !generating && <p className="text-sm text-slate-500">Configure a report and click generate to preview it here.</p>}
        {generating && (
          <div className="flex items-center gap-2 text-slate-400 text-sm py-12 justify-center">
            <Loader2 size={16} className="animate-spin" /> Compiling report from live incident data...
          </div>
        )}
        {report && <pre className="mono text-xs text-slate-300 whitespace-pre-wrap leading-relaxed">{report}</pre>}
      </Card>
    </div>
  )
}
