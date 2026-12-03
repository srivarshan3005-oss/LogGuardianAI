import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, Check, Copy, Pause, Pencil, Play, RefreshCw, Sparkles, Square, User } from 'lucide-react'
import AttachmentChips from './AttachmentChips'
import MarkdownContent from './MarkdownContent'
import { copyText } from '../../utils/clipboard'
import { useTheme } from '../../hooks/useTheme'
import { getVoiceCapabilities, synthesizeLocal } from '../../services/voiceService'

function IconButton({ label, onClick, disabled, children }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} aria-label={label} title={label}
      className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-500/15 hover:text-slate-200 disabled:opacity-40 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400">
      {children}
    </button>
  )
}

function Meta({ message }) {
  const parts = []
  if (message.provider) parts.push(message.model ? `${message.provider} · ${message.model}` : message.provider)
  if (message.prompt_tokens != null || message.completion_tokens != null) {
    parts.push(`${message.prompt_tokens ?? '?'} in / ${message.completion_tokens ?? '?'} out tokens`)
  }
  return parts.length ? <span className="text-[11px] text-slate-500">{parts.join(' · ')}</span> : null
}

/**
 * One chat message. `streaming` renders the in-flight assistant answer (no actions yet).
 * Actions: copy (all), edit (user messages), regenerate (only the last assistant message).
 */
export default function MessageBubble({ message, streaming = false, isLastAssistant = false, busy = false, conversationId = null, onEdit, onRegenerate, onOpenAttachment }) {
  const { theme } = useTheme()
  const [copied, setCopied] = useState(false)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(message.content)
  const [speechState, setSpeechState] = useState('idle')
  const [speechRate, setSpeechRate] = useState(1)
  const dark = theme === 'dark'
  const isUser = message.role === 'user'

  async function copy() {
    if (await copyText(message.content)) {
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    }
  }

  const audioRef = useRef(null)
  const [localTts, setLocalTts] = useState(false)
  const [speechError, setSpeechError] = useState('')

  useEffect(() => {
    let alive = true
    if (conversationId && !isUser) getVoiceCapabilities().then((c) => { if (alive) setLocalTts(c.localTts) })
    return () => { alive = false }
  }, [conversationId, isUser])

  useEffect(() => () => {
    if (audioRef.current) { audioRef.current.pause(); URL.revokeObjectURL(audioRef.current.src) }
    if ('speechSynthesis' in window) window.speechSynthesis.cancel()
  }, [])

  const useLocal = localTts && !!conversationId
  const canSpeak = useLocal || 'speechSynthesis' in window

  async function speakLocal() {
    if (speechState === 'playing') { audioRef.current?.pause(); setSpeechState('paused'); return }
    if (speechState === 'paused') { audioRef.current?.play(); setSpeechState('playing'); return }
    setSpeechError(''); setSpeechState('loading')
    try {
      const url = await synthesizeLocal(conversationId, message.content, speechRate)
      const audio = new Audio(url)
      audio.onended = () => { setSpeechState('idle'); URL.revokeObjectURL(url) }
      audio.onerror = () => setSpeechState('idle')
      audioRef.current = audio
      await audio.play()
      setSpeechState('playing')
    } catch (error) {
      setSpeechState('idle')
      setSpeechError(error?.response?.data?.detail || 'Could not generate speech locally.')
    }
  }

  function speak() {
    if (useLocal) { speakLocal(); return }
    if (!('speechSynthesis' in window) || !window.SpeechSynthesisUtterance) return
    if (speechState === 'playing') { window.speechSynthesis.pause(); setSpeechState('paused'); return }
    if (speechState === 'paused') { window.speechSynthesis.resume(); setSpeechState('playing'); return }
    window.speechSynthesis.cancel()
    const utterance = new window.SpeechSynthesisUtterance(message.content)
    utterance.rate = speechRate
    utterance.onend = () => setSpeechState('idle')
    utterance.onerror = () => setSpeechState('idle')
    setSpeechState('playing')
    window.speechSynthesis.speak(utterance)
  }

  function stopSpeech() {
    if (audioRef.current) { audioRef.current.pause(); audioRef.current.currentTime = 0 }
    if ('speechSynthesis' in window) window.speechSynthesis.cancel()
    setSpeechState('idle')
  }

  function saveEdit() {
    const text = draft.trim()
    if (!text) return
    setEditing(false)
    if (text !== message.content) onEdit(message.id, text)
  }

  return (
    <article className="group mx-auto flex w-full max-w-3xl gap-3 px-3 py-3" aria-label={isUser ? 'Your message' : 'Assistant message'}>
      <div className={`mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${isUser ? 'bg-slate-600 text-white' : 'bg-gradient-to-br from-cyan-400 to-indigo-600 text-white'}`} aria-hidden="true">
        {isUser ? <User size={16} /> : <Sparkles size={16} />}
      </div>
      <div className="min-w-0 flex-1">
        <p className="mb-1 text-xs font-semibold text-slate-500">{isUser ? 'You' : 'LogGuardian AI'}</p>

        {editing ? (
          <div>
            <textarea value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Edit your message" rows={Math.min(10, draft.split('\n').length + 1)}
              className={`w-full resize-y rounded-xl border p-2 text-[15px] outline-none focus:ring-2 focus:ring-cyan-500/50 ${dark ? 'border-white/15 bg-[#0B1220] text-slate-100' : 'border-slate-300 bg-white text-slate-900'}`} />
            <div className="mt-2 flex gap-2">
              <button type="button" onClick={saveEdit} disabled={!draft.trim()} className="rounded-lg bg-cyan-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-cyan-800 disabled:opacity-40">Save &amp; resend</button>
              <button type="button" onClick={() => { setEditing(false); setDraft(message.content) }} className={`rounded-lg px-3 py-1.5 text-sm ${dark ? 'bg-white/10' : 'bg-slate-100'}`}>Cancel</button>
            </div>
            <p className="mt-1 text-[11px] text-slate-500">Messages after this one will be replaced by a new answer.</p>
          </div>
        ) : isUser ? (
          <>
            {message.attachments?.length > 0 && <div className="mb-2"><AttachmentChips files={message.attachments} onOpen={onOpenAttachment} /></div>}
            <p className="whitespace-pre-wrap break-words text-[15px] leading-relaxed">{message.content}</p>
          </>
        ) : (
          <>
            <MarkdownContent text={message.content} />
            {streaming && <span className="ml-0.5 inline-block h-4 w-2 animate-pulse bg-cyan-400 align-middle" aria-hidden="true" />}
          </>
        )}

        {message.status === 'stopped' && <p className="mt-1 text-xs text-amber-500">Generation stopped — this answer is incomplete.</p>}
        {message.status === 'error' && (
          <p className="mt-1 flex items-center gap-1 text-xs text-red-400"><AlertTriangle size={12} aria-hidden="true" />The response was interrupted by an error — it is incomplete.</p>
        )}

        {!streaming && !editing && (
          <div className="mt-1 flex items-center gap-1 opacity-100 md:opacity-0 md:transition-opacity md:group-focus-within:opacity-100 md:group-hover:opacity-100">
            <IconButton label={copied ? 'Copied' : 'Copy message'} onClick={copy}>
              {copied ? <Check size={15} aria-hidden="true" /> : <Copy size={15} aria-hidden="true" />}
            </IconButton>
            {isUser && onEdit && <IconButton label="Edit message" onClick={() => { setDraft(message.content); setEditing(true) }} disabled={busy}><Pencil size={15} aria-hidden="true" /></IconButton>}
            {isLastAssistant && onRegenerate && <IconButton label="Regenerate response" onClick={onRegenerate} disabled={busy}><RefreshCw size={15} aria-hidden="true" /></IconButton>}
            {!isUser && <><IconButton label={speechState === 'playing' ? 'Pause reading' : speechState === 'paused' ? 'Resume reading' : speechState === 'loading' ? 'Preparing audio' : useLocal ? 'Read response aloud (local voice)' : 'Read response aloud'} onClick={speak} disabled={!canSpeak || speechState === 'loading'}>{speechState === 'playing' ? <Pause size={15} aria-hidden="true" /> : <Play size={15} aria-hidden="true" />}</IconButton>{speechState !== 'idle' && <IconButton label="Stop reading" onClick={stopSpeech}><Square size={14} aria-hidden="true" /></IconButton>}<select aria-label="Speech playback speed" value={speechRate} onChange={(event) => setSpeechRate(Number(event.target.value))} className="rounded border border-slate-500/30 bg-transparent px-1 py-0.5 text-[10px] text-slate-500"><option value={0.8}>0.8×</option><option value={1}>1×</option><option value={1.2}>1.2×</option><option value={1.5}>1.5×</option></select></>}
            {!isUser && <Meta message={message} />}
            {speechError && <span role="alert" className="text-[11px] text-red-400">{speechError}</span>}
          </div>
        )}
      </div>
    </article>
  )
}
