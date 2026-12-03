import { useState, useEffect, useCallback, useRef } from 'react'
import { Copy, Sparkles, Loader2, MessageCircle } from 'lucide-react'
import Card from '../components/Card'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import EmptyState from '../components/EmptyState'
import { SourceIndicator, ProviderBadge } from '../components/AIResponseCard/Badges'
import * as incidentService from '../services/incidentService'
import * as commsService from '../services/commsService'
import { COMMS_CHANNELS } from '../utils/constants'
import { useToast } from '../hooks/useToast'

export default function CommsPage() {
  const [incidents, setIncidents] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [selectedId, setSelectedId] = useState(null)
  const [channel, setChannel] = useState('slack')
  const [message, setMessage] = useState('')
  const [source, setSource] = useState('template')
  const [provider, setProvider] = useState('none')
  const [messageLoading, setMessageLoading] = useState(false)
  const [copied, setCopied] = useState(false)
  const copiedTimeoutRef = useRef(null)
  const toast = useToast()

  useEffect(() => {
    return () => {
      if (copiedTimeoutRef.current) clearTimeout(copiedTimeoutRef.current)
    }
  }, [])

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await incidentService.listIncidents()
      setIncidents(data)
      if (data.length) setSelectedId((prev) => prev || data[0].id)
    } catch (err) {
      setError(err.message || 'Failed to load incidents')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const fetchMessage = useCallback(async (enhance = false) => {
    if (!selectedId) return
    setMessageLoading(true)
    try {
      const data = await commsService.generateMessage(selectedId, channel, enhance)
      setMessage(data.message)
      setSource(data.source)
      setProvider(data.provider)
    } catch (err) {
      toast.error(err.message || 'Failed to generate message')
    } finally {
      setMessageLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, channel])

  useEffect(() => { fetchMessage(false) }, [fetchMessage])

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(message)
      setCopied(true)
      copiedTimeoutRef.current = setTimeout(() => setCopied(false), 1800)
    } catch {
      toast.error('Clipboard access unavailable — select and copy manually.')
    }
  }

  if (loading) return <LoadingState label="Loading incidents..." />
  if (error) return <ErrorState message={error} onRetry={load} />
  if (!incidents.length) {
    return <EmptyState icon={MessageCircle} title="No incidents to communicate yet" description="Upload logs to generate incident messages." />
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 slide-in">
      <Card className="p-4 space-y-4 h-fit">
        <div>
          <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-2">Incident</p>
          <select
            value={selectedId || ''}
            onChange={(e) => setSelectedId(e.target.value)}
            className="w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200"
          >
            {incidents.map((inc) => (
              <option key={inc.id} value={inc.id}>{inc.id} — {inc.title} ({inc.service})</option>
            ))}
          </select>
        </div>
        <div>
          <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide mb-2">Channel</p>
          <div className="space-y-1.5">
            {COMMS_CHANNELS.map((c) => (
              <button
                key={c.id}
                onClick={() => setChannel(c.id)}
                className={`w-full flex items-center gap-2 px-3 py-2 rounded-lg text-sm border ${channel === c.id ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 text-slate-400 hover:bg-white/5'}`}
              >
                {c.label}
              </button>
            ))}
          </div>
        </div>
      </Card>

      <Card className="p-6 lg:col-span-2">
        <div className="flex items-center justify-between mb-3">
          <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide flex items-center gap-2">
            {COMMS_CHANNELS.find((c) => c.id === channel)?.label} preview
            {source === 'ai' && (
              <span className="flex items-center gap-1.5">
                <SourceIndicator source={source} />
                <ProviderBadge provider={provider} />
              </span>
            )}
          </p>
          <div className="flex items-center gap-2">
            <button
              onClick={() => fetchMessage(true)}
              disabled={messageLoading}
              className="text-xs px-3 py-1.5 rounded-lg border border-white/10 text-slate-300 hover:bg-white/5 flex items-center gap-1.5 disabled:opacity-50"
            >
              {messageLoading ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} />}
              {messageLoading ? 'Polishing...' : 'Enhance with AI'}
            </button>
            <button onClick={copy} className="text-xs px-3 py-1.5 rounded-lg border border-white/10 text-slate-300 hover:bg-white/5 flex items-center gap-1.5">
              <Copy size={13} /> {copied ? 'Copied!' : 'Copy to clipboard'}
            </button>
          </div>
        </div>
        {messageLoading && !message ? (
          <LoadingState label="Generating message..." />
        ) : (
          <pre className="mono text-xs bg-black/30 border border-white/10 rounded-xl p-4 text-slate-300 whitespace-pre-wrap leading-relaxed">{message}</pre>
        )}
      </Card>
    </div>
  )
}
