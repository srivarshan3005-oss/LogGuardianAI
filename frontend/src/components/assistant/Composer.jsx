import { useEffect, useRef, useState } from 'react'
import { Mic, MicOff, Paperclip, SendHorizontal, Square } from 'lucide-react'
import { useTheme } from '../../hooks/useTheme'
import { ACCEPT_ATTR } from '../../utils/attachments'
import AttachmentChips from './AttachmentChips'
import apiClient from '../../api/apiClient'

export const MAX_MESSAGE_CHARS = 32000

export default function Composer({ onSend, onStop, streaming, disabled = false, initialValue = '', placeholder = 'Message LogGuardian AI…', attachments = null, onOpenAttachment, ensureConversation }) {
  const { theme } = useTheme()
  const [value, setValue] = useState(initialValue)
  const ref = useRef(null)
  const fileInput = useRef(null)
  const recorderRef = useRef(null)
  const streamRef = useRef(null)
  const chunksRef = useRef([])
  const timerRef = useRef(null)
  const stopLimitRef = useRef(null)
  const [recording, setRecording] = useState(false)
  const [transcribing, setTranscribing] = useState(false)
  const [recordSeconds, setRecordSeconds] = useState(0)
  const [voiceError, setVoiceError] = useState('')

  useEffect(() => {
    setValue(initialValue)
  }, [initialValue])

  // Grow with content up to ~8 lines.
  useEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`
  }, [value])

  const tooLong = value.length > MAX_MESSAGE_CHARS
  const uploading = !!attachments?.uploading
  const canSend = !disabled && !streaming && value.trim().length > 0 && !tooLong && !uploading

  async function submit() {
    if (!canSend) return
    const text = value
    setValue('')
    const ok = await onSend(text)
    if (ok === false) setValue(text) // rejected before the server accepted it: give the text back
  }

  function onPaste(e) {
    const files = e.clipboardData?.files
    // Pasted screenshots/files become attachments; pasted text is left alone.
    if (attachments && files?.length && !e.clipboardData.getData('text')) {
      e.preventDefault()
      attachments.addFiles(files)
    }
  }

  function onPick(e) {
    if (e.target.files?.length) attachments?.addFiles(e.target.files)
    e.target.value = ''   // allow picking the same file again
  }

  async function toggleVoice() {
    if (recording) { recorderRef.current?.stop(); return }
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      setVoiceError('Audio recording is not supported in this browser.'); return
    }
    setVoiceError('')
    try {
      if (!ensureConversation) throw new Error('Start a conversation before recording audio.')
      const conversationId = await ensureConversation()
      if (!conversationId) throw new Error('Could not create a conversation for this recording. Try again.')
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      streamRef.current = stream
      const mimeType = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4'].find((type) => window.MediaRecorder.isTypeSupported?.(type))
      const recorder = new window.MediaRecorder(stream, mimeType ? { mimeType } : undefined)
      recorderRef.current = recorder; chunksRef.current = []; setRecordSeconds(0)
      recorder.ondataavailable = (event) => { if (event.data?.size) chunksRef.current.push(event.data) }
      recorder.onstop = async () => {
        clearInterval(timerRef.current); clearTimeout(stopLimitRef.current)
        stream.getTracks().forEach((track) => track.stop())
        streamRef.current = null; setRecording(false)
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || 'audio/webm' })
        if (!blob.size) { setVoiceError('No audio was recorded. Try again.'); return }
        if (blob.size > 25 * 1024 * 1024) { setVoiceError('Recording exceeded the 25 MB upload limit.'); return }
        setTranscribing(true)
        try {
          const form = new FormData()
          form.append('conversation_id', conversationId)
          form.append('file', blob, recorder.mimeType.includes('mp4') ? 'recording.mp4' : 'recording.webm')
          const { data } = await apiClient.post('/multimodal/transcribe', form, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 })
          setValue((current) => `${current}${current && !current.endsWith(' ') ? ' ' : ''}${data.transcript}`.slice(0, MAX_MESSAGE_CHARS))
        } catch (error) {
          setVoiceError(error?.response?.data?.detail || 'Transcription failed. Check provider configuration and consent, then retry.')
        } finally { setTranscribing(false) }
      }
      recorder.start(1000); setRecording(true)
      timerRef.current = setInterval(() => setRecordSeconds((seconds) => seconds + 1), 1000)
      stopLimitRef.current = window.setTimeout(() => { if (recorder.state === 'recording') recorder.stop() }, 60000)
    } catch (error) {
      streamRef.current?.getTracks().forEach((track) => track.stop())
      streamRef.current = null
      setVoiceError(error?.message || 'Microphone permission was denied or recording could not start.')
    }
  }

  useEffect(() => () => {
    clearInterval(timerRef.current)
    clearTimeout(stopLimitRef.current)
    streamRef.current?.getTracks().forEach((track) => track.stop())
    if (recorderRef.current?.state === 'recording') recorderRef.current.stop()
  }, [])


  function onKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      submit()
    } else if (e.key === 'Escape' && streaming) {
      onStop()
    }
  }

  const dark = theme === 'dark'
  return (
    <div className="mx-auto w-full max-w-3xl px-3 pb-3 pt-2">
      <div className={`rounded-2xl border p-2 ${dark ? 'border-white/15 bg-[#0B1220]' : 'border-slate-300 bg-white'} focus-within:ring-2 focus-within:ring-cyan-500/50`}>
        {attachments && attachments.items.length > 0 && (
          <div className="px-1 pb-2">
            <AttachmentChips items={attachments.items} onRemove={attachments.remove} onOpen={onOpenAttachment} />
          </div>
        )}
        <div className="flex items-end gap-2">
        {attachments && (
          <>
            <input ref={fileInput} type="file" multiple accept={ACCEPT_ATTR} onChange={onPick} className="hidden" aria-label="Choose files to attach" tabIndex={-1} />
            <button type="button" onClick={() => fileInput.current?.click()} disabled={disabled || streaming} aria-label="Attach files"
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-slate-400 hover:bg-slate-500/15 hover:text-slate-100 disabled:opacity-40 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400">
              <Paperclip size={18} aria-hidden="true" />
            </button>
          </>
        )}
        <button type="button" onClick={toggleVoice} disabled={disabled || streaming || transcribing} aria-label={recording ? 'Stop voice recording' : 'Start voice recording'} title="Records up to 60 seconds. Transcribed on this machine when the local Whisper engine is installed; otherwise sent to your configured provider when you stop"
          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl hover:bg-slate-500/15 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 disabled:opacity-40 ${recording ? 'text-red-400' : 'text-slate-400'}`}>
          {recording ? <MicOff size={18} aria-hidden="true" /> : <Mic size={18} aria-hidden="true" />}
        </button>
        <textarea
          ref={ref}
          rows={1}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={onKeyDown}
          onPaste={onPaste}
          disabled={disabled}
          placeholder={placeholder}
          aria-label="Message"
          className={`max-h-[200px] flex-1 resize-none bg-transparent px-2 py-2 text-[15px] outline-none ${dark ? 'text-slate-100 placeholder:text-slate-500' : 'text-slate-900 placeholder:text-slate-400'}`}
        />
        {streaming ? (
          <button type="button" onClick={onStop} aria-label="Stop generating"
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-600 text-white hover:bg-slate-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400">
            <Square size={16} fill="currentColor" aria-hidden="true" />
          </button>
        ) : (
          <button type="button" onClick={submit} disabled={!canSend} aria-label="Send message"
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-cyan-700 to-indigo-700 text-white disabled:cursor-not-allowed disabled:opacity-40 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400">
            <SendHorizontal size={18} aria-hidden="true" />
          </button>
        )}
        </div>
      </div>
      {voiceError && <p role="status" className="px-2 pt-1 text-[11px] text-amber-500">{voiceError}</p>}
      {recording && <p role="status" className="px-2 pt-1 text-[11px] text-red-400">Recording · {recordSeconds}s / 60s maximum</p>}
      {transcribing && <p role="status" className="px-2 pt-1 text-[11px] text-cyan-500">Transcribing audio… transcript will be inserted for your review before sending.</p>}
      <div className="mt-1 flex justify-between px-2 text-[11px] text-slate-500">
        <span>{uploading ? 'Waiting for uploads to finish…' : <>Enter to send · Shift+Enter for a new line{streaming ? ' · Esc to stop' : ''} · Voice is transcribed locally when Whisper is installed, otherwise by your configured provider (quotas may apply).</>}</span>
        {value.length > MAX_MESSAGE_CHARS * 0.8 && (
          <span className={tooLong ? 'text-red-400' : ''} role={tooLong ? 'alert' : undefined}>
            {value.length.toLocaleString()} / {MAX_MESSAGE_CHARS.toLocaleString()}
          </span>
        )}
      </div>
    </div>
  )
}
