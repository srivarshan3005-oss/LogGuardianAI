import { useState, useEffect, useCallback } from 'react'
import {
  Sparkles, Server, RefreshCw, Volume2, VolumeX, Loader2,
  ListChecks, Rocket, BookOpen,
} from 'lucide-react'
import Card from '../components/Card'
import Badge from '../components/Badge'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import EmptyState from '../components/EmptyState'
import AIResponseCard from '../components/AIResponseCard'
import * as incidentService from '../services/incidentService'
import * as aiService from '../services/aiService'
import { useToast } from '../hooks/useToast'

export default function AnalysisPage() {
  const [incidents, setIncidents] = useState([])
  const [incidentsLoading, setIncidentsLoading] = useState(true)
  const [incidentsError, setIncidentsError] = useState(null)
  const [selectedId, setSelectedId] = useState(null)

  const [analysis, setAnalysis] = useState(null)
  const [analysisLoading, setAnalysisLoading] = useState(false)
  const [similar, setSimilar] = useState([])
  const [runbook, setRunbook] = useState(null)
  const [runbookLoading, setRunbookLoading] = useState(false)
  const [speakingId, setSpeakingId] = useState(null)
  const toast = useToast()

  const loadIncidents = useCallback(async () => {
    setIncidentsLoading(true)
    setIncidentsError(null)
    try {
      const data = await incidentService.listIncidents()
      setIncidents(data)
      if (data.length && !selectedId) setSelectedId(data[0].id)
    } catch (err) {
      setIncidentsError(err.message || 'Failed to load incidents')
    } finally {
      setIncidentsLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => { loadIncidents() }, [loadIncidents])

  const active = incidents.find((i) => i.id === selectedId)

  const loadAnalysis = useCallback(async (incidentId, refresh = false) => {
    setAnalysisLoading(true)
    setRunbook(null)
    try {
      const [analysisData, similarData] = await Promise.all([
        aiService.getAnalysis(incidentId, { refresh }),
        aiService.getSimilarIncidents(incidentId),
      ])
      setAnalysis(analysisData)
      setSimilar(similarData)
    } catch (err) {
      toast.error(err.message || 'Analysis failed')
    } finally {
      setAnalysisLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (selectedId) loadAnalysis(selectedId)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId])

  const generateRunbook = async () => {
    if (!selectedId) return
    setRunbookLoading(true)
    try {
      const data = await aiService.generateRunbook(selectedId)
      setRunbook(data.steps)
    } catch (err) {
      toast.error(err.message || 'Runbook generation failed')
    } finally {
      setRunbookLoading(false)
    }
  }

  const speak = (text, id) => {
    if (!('speechSynthesis' in window)) return
    window.speechSynthesis.cancel()
    if (speakingId === id) { setSpeakingId(null); return }
    const utter = new SpeechSynthesisUtterance(text)
    utter.onend = () => setSpeakingId(null)
    setSpeakingId(id)
    window.speechSynthesis.speak(utter)
  }

  useEffect(() => () => { if ('speechSynthesis' in window) window.speechSynthesis.cancel() }, [])

  if (incidentsLoading) return <LoadingState label="Loading incidents..." />
  if (incidentsError) return <ErrorState message={incidentsError} onRetry={loadIncidents} />
  if (!incidents.length) {
    return (
      <EmptyState
        icon={Sparkles}
        title="No incidents detected yet"
        description="Upload logs to let LogGuardian cluster them into incidents for AI analysis."
      />
    )
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 slide-in">
      <Card className="p-4 lg:col-span-1 h-fit">
        <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-3">Detected incidents</p>
        <div className="space-y-2 max-h-[600px] overflow-y-auto pr-1">
          {incidents.map((inc) => (
            <button
              key={inc.id}
              onClick={() => setSelectedId(inc.id)}
              className={`w-full text-left p-3 rounded-xl border transition-colors ${
                selectedId === inc.id ? 'border-cyan-500/50 bg-cyan-500/10' : 'border-white/10 hover:bg-white/5'
              }`}
            >
              <div className="flex items-center justify-between mb-1">
                <span className="text-xs font-mono text-slate-500">{inc.id}</span>
                <Badge level={inc.severity} />
              </div>
              <p className="text-sm text-slate-200 font-medium truncate">{inc.title}</p>
              <div className="flex items-center justify-between mt-1">
                <p className="text-xs text-slate-500">{inc.service} · {inc.count} occurrences</p>
                <span
                  className={`text-[10px] font-bold px-1.5 py-0.5 rounded-full ${inc.score >= 70 ? 'bg-red-500/15 text-red-300' : inc.score >= 40 ? 'bg-amber-500/15 text-amber-300' : 'bg-slate-500/15 text-slate-400'}`}
                  title="Incident score — blends severity, frequency, and recency"
                >
                  {Math.round(inc.score)}
                </span>
              </div>
            </button>
          ))}
        </div>
      </Card>

      <Card className="p-6 lg:col-span-2">
        {active && (
          <>
            <div className="flex items-start justify-between mb-5">
              <div>
                <div className="flex items-center gap-2 mb-1">
                  <span className="text-xs font-mono text-slate-500">{active.id}</span>
                  <Badge level={active.severity} />
                  <span
                    className={`text-[10px] font-bold px-1.5 py-0.5 rounded-full ${active.score >= 70 ? 'bg-red-500/15 text-red-300' : active.score >= 40 ? 'bg-amber-500/15 text-amber-300' : 'bg-slate-500/15 text-slate-400'}`}
                  >
                    Score {Math.round(active.score)}
                  </span>
                </div>
                <h2 className="text-lg font-bold text-white">{active.title}</h2>
                <p className="text-sm text-slate-500 mt-1">
                  <Server size={13} className="inline mr-1" />{active.service} · {active.module}
                </p>
              </div>
              <div className="flex items-center gap-2">
                {analysis && (
                  <button
                    onClick={() => speak(`${active.title} in ${active.service}. Root cause: ${analysis.root_cause} Suggested fix: ${analysis.fix}`, active.id)}
                    className="p-2 rounded-lg border border-white/10 hover:bg-white/5 text-slate-400"
                    title={speakingId === active.id ? 'Stop reading aloud' : 'Read analysis aloud'}
                    aria-label={speakingId === active.id ? 'Stop reading aloud' : 'Read analysis aloud'}
                  >
                    {speakingId === active.id ? <VolumeX size={15} className="text-cyan-400" /> : <Volume2 size={15} />}
                  </button>
                )}
                <button
                  onClick={() => loadAnalysis(active.id, true)}
                  className="p-2 rounded-lg border border-white/10 hover:bg-white/5 text-slate-400"
                  title="Re-run analysis"
                  aria-label="Re-run analysis"
                >
                  <RefreshCw size={15} className={analysisLoading ? 'animate-spin' : ''} />
                </button>
              </div>
            </div>

            <pre className="mono text-xs bg-black/30 border border-white/10 rounded-xl p-4 mb-5 text-slate-400 overflow-x-auto">{active.sample_raw}</pre>

            {analysisLoading && !analysis && <LoadingState label="Running AI root-cause analysis..." />}

            {analysis && (
              <div className="space-y-5">
                <AIResponseCard response={analysis} />

                {analysis.recovery_steps?.length > 0 && (
                  <div>
                    <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-1.5">Recovery steps</p>
                    <ol className="space-y-1.5">
                      {analysis.recovery_steps.map((step, i) => (
                        <li key={i} className="text-sm text-slate-300 flex gap-2">
                          <span className="text-cyan-400 font-mono text-xs mt-0.5">{i + 1}.</span> {step}
                        </li>
                      ))}
                    </ol>
                  </div>
                )}

                <div className="pt-2 border-t border-white/10">
                  <div className="flex items-center justify-between mb-2">
                    <p className="text-xs font-semibold text-indigo-400 uppercase tracking-wide flex items-center gap-1.5">
                      <ListChecks size={13} /> AI runbook
                    </p>
                    <button
                      onClick={generateRunbook}
                      className="text-[11px] px-2.5 py-1 rounded-lg border border-white/10 text-slate-300 hover:bg-white/5 flex items-center gap-1.5"
                    >
                      {runbookLoading ? <Loader2 size={12} className="animate-spin" /> : <Rocket size={12} />}
                      {runbook ? 'Regenerate runbook' : 'Generate runbook'}
                    </button>
                  </div>
                  {runbook && (
                    <ol className="space-y-1.5 bg-indigo-500/5 border border-indigo-500/20 rounded-xl p-4">
                      {runbook.map((step, i) => (
                        <li key={i} className="text-sm text-slate-300 flex gap-2">
                          <span className="text-indigo-400 font-mono text-xs mt-0.5">{i + 1}.</span> {step}
                        </li>
                      ))}
                    </ol>
                  )}
                </div>

                {similar.length > 0 && (
                  <div className="pt-2 border-t border-white/10">
                    <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-2 flex items-center gap-1.5">
                      <BookOpen size={13} /> Similar past incidents
                    </p>
                    <div className="space-y-2">
                      {similar.map((s) => (
                        <div key={s.id} className="p-3 rounded-xl border border-white/10 bg-white/[0.02]">
                          <div className="flex items-center justify-between mb-1">
                            <span className="text-xs font-mono text-slate-500">{s.id} · {s.service}</span>
                            <Badge level={s.severity} />
                          </div>
                          <p className="text-xs text-slate-300">{s.root_cause}</p>
                          <p className="text-[11px] text-emerald-400 mt-1">Previously resolved in {s.eta}: {s.fix}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </Card>
    </div>
  )
}
