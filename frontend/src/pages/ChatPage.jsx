import { useState, useEffect, useRef } from 'react'
import { Send, Loader2, Bot, User, Volume2, VolumeX } from 'lucide-react'
import Card from '../components/Card'
import { SourceIndicator, ProviderBadge } from '../components/AIResponseCard/Badges'
import * as aiService from '../services/aiService'

const SUGGESTIONS = [
  'Why did the application crash?',
  'Show authentication failures',
  'What should I fix first?',
  'How many errors exist?',
]

export default function ChatPage() {
  const [messages, setMessages] = useState([
    { role: 'assistant', content: "I've indexed your uploaded logs. Ask me anything — for example, \"why did the application crash?\" or \"show authentication failures.\"" },
  ])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [speakingIdx, setSpeakingIdx] = useState(null)
  const bottomRef = useRef(null)

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages])
  useEffect(() => () => { if ('speechSynthesis' in window) window.speechSynthesis.cancel() }, [])

  const speak = (text, idx) => {
    if (!('speechSynthesis' in window)) return
    window.speechSynthesis.cancel()
    if (speakingIdx === idx) { setSpeakingIdx(null); return }
    const utter = new SpeechSynthesisUtterance(text)
    utter.onend = () => setSpeakingIdx(null)
    setSpeakingIdx(idx)
    window.speechSynthesis.speak(utter)
  }

  const send = async (msg) => {
    const content = msg ?? input
    if (!content.trim()) return
    setMessages((m) => [...m, { role: 'user', content }])
    setInput('')
    setLoading(true)
    try {
      const { reply, source, provider } = await aiService.sendChatMessage(content)
      setMessages((m) => [...m, { role: 'assistant', content: reply, source, provider }])
    } catch (err) {
      setMessages((m) => [...m, { role: 'assistant', content: `Sorry, I couldn't reach the backend: ${err.message}` }])
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="max-w-3xl mx-auto slide-in">
      <Card className="flex flex-col h-[75vh] min-h-[420px] sm:h-[640px]">
        <div className="p-4 border-b border-white/10 flex items-center gap-2">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-cyan-400 to-indigo-600 flex items-center justify-center">
            <Bot size={16} className="text-white" />
          </div>
          <div>
            <p className="text-sm font-semibold text-slate-200">AI incident assistant</p>
            <p className="text-[11px] text-slate-500">Grounded in real stored log entries via the backend</p>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {messages.map((m, i) => (
            <div key={i} className={`flex gap-2.5 ${m.role === 'user' ? 'flex-row-reverse' : ''}`}>
              <div className={`w-7 h-7 rounded-lg shrink-0 flex items-center justify-center ${m.role === 'user' ? 'bg-indigo-500/20' : 'bg-cyan-500/20'}`}>
                {m.role === 'user' ? <User size={14} className="text-indigo-300" /> : <Bot size={14} className="text-cyan-300" />}
              </div>
              <div className={`group relative max-w-[75%] rounded-2xl px-4 py-2.5 text-sm leading-relaxed whitespace-pre-wrap ${
                m.role === 'user' ? 'bg-indigo-500/15 text-slate-100' : 'bg-white/5 text-slate-300 border border-white/10'
              }`}>
                {m.content}
                {m.role === 'assistant' && (
                  <button
                    onClick={() => speak(m.content, i)}
                    aria-label={speakingIdx === i ? 'Stop reading aloud' : 'Read message aloud'}
                    title={speakingIdx === i ? 'Stop reading aloud' : 'Read message aloud'}
                    className="absolute -right-8 top-1 p-1.5 rounded-lg text-slate-500 hover:text-cyan-400 opacity-0 group-hover:opacity-100 transition-opacity"
                  >
                    {speakingIdx === i ? <VolumeX size={13} className="text-cyan-400" /> : <Volume2 size={13} />}
                  </button>
                )}
                {m.role === 'assistant' && m.source && (
                  <div className="flex gap-1.5 mt-2">
                    <SourceIndicator source={m.source} />
                    <ProviderBadge provider={m.provider} />
                  </div>
                )}
              </div>
            </div>
          ))}
          {loading && (
            <div className="flex gap-2.5">
              <div className="w-7 h-7 rounded-lg bg-cyan-500/20 flex items-center justify-center"><Bot size={14} className="text-cyan-300" /></div>
              <div className="bg-white/5 border border-white/10 rounded-2xl px-4 py-2.5 text-sm text-slate-400 flex items-center gap-2">
                <Loader2 size={14} className="animate-spin" /> Analyzing logs...
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        <div className="p-3 border-t border-white/10">
          <div className="flex gap-2 mb-2 flex-wrap">
            {SUGGESTIONS.map((s) => (
              <button key={s} onClick={() => send(s)} className="text-[11px] px-2.5 py-1 rounded-full border border-white/10 text-slate-400 hover:bg-white/5">
                {s}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-2">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && send()}
              placeholder="Ask about your logs..."
              aria-label="Ask about your logs"
              className="flex-1 bg-white/5 border border-white/10 rounded-xl px-4 py-2.5 text-sm text-slate-200 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-cyan-500/40"
            />
            <button onClick={() => send()} aria-label="Send message" className="p-2.5 rounded-xl bg-gradient-to-r from-cyan-500 to-indigo-600 text-white">
              <Send size={16} />
            </button>
          </div>
        </div>
      </Card>
    </div>
  )
}
