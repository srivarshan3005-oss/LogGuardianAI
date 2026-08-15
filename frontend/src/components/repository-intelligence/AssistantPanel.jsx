import { useState, useCallback, useEffect, useRef } from 'react'
import {
  MessageSquare, Plus, Trash2, Send, Loader2, Sparkles, Boxes, Lightbulb, ArrowRight, FileCode,
} from 'lucide-react'
import LoadingState from '../LoadingState'
import EmptyState from '../EmptyState'
import * as repositoryService from '../../services/repositoryService'
import { useToast } from '../../hooks/useToast'

const INNER_TABS = [
  { id: 'chat', label: 'Ask', icon: MessageSquare },
  { id: 'architecture', label: 'Architecture', icon: Boxes },
  { id: 'suggestions', label: 'Suggestions', icon: Lightbulb },
]

const SEVERITY_STYLES = {
  high: 'bg-red-500/15 border-red-500/30 text-red-300',
  medium: 'bg-amber-500/15 border-amber-500/30 text-amber-300',
  low: 'bg-cyan-500/15 border-cyan-500/30 text-cyan-300',
  info: 'bg-white/5 border-white/10 text-slate-400',
}

const CATEGORY_LABELS = {
  related_files: 'Related file',
  impacted_files: 'Impacted file',
  refactoring: 'Refactoring',
  missing_tests: 'Missing tests',
  performance: 'Performance',
  security: 'Security',
  documentation: 'Documentation',
  error: 'Error',
}

function SeverityBadge({ severity }) {
  return (
    <span className={`shrink-0 px-1.5 py-0.5 rounded-md border text-[9px] font-semibold uppercase tracking-wide ${SEVERITY_STYLES[severity] || SEVERITY_STYLES.info}`}>
      {severity}
    </span>
  )
}

function Citations({ citations, repoId, onOpenFile }) {
  if (!citations || citations.length === 0) return null
  return (
    <div className="flex flex-wrap gap-1 mt-1.5">
      {citations.map((c, i) => (
        <button
          key={i}
          onClick={() => onOpenFile(repoId, c.path || c.file_path, c.line_number || null, c.name || '')}
          disabled={!(c.path || c.file_path)}
          className="px-1.5 py-0.5 rounded-md bg-white/5 border border-white/10 text-[10px] font-mono text-slate-400 hover:border-cyan-500/30 disabled:opacity-40 disabled:cursor-default"
        >
          {c.type === 'symbol' ? `${c.name} (${c.file_path || ''})` : c.path}
        </button>
      ))}
    </div>
  )
}

/** Chat sub-tab: conversation list on the left, active thread on the right.
 * A brand-new panel starts with no conversation selected — the first
 * message sent creates one automatically (Assistant Conversation API is
 * "start on first message", not "must create explicitly first"). */
function ChatTab({ repoId, onOpenFile }) {
  const toast = useToast()
  const [conversations, setConversations] = useState(null)
  const [conversationsLoading, setConversationsLoading] = useState(false)
  const [activeId, setActiveId] = useState(null)
  const [active, setActive] = useState(null)
  const [activeLoading, setActiveLoading] = useState(false)
  const [draft, setDraft] = useState('')
  const [pathFilter, setPathFilter] = useState('')
  const [sending, setSending] = useState(false)
  const bottomRef = useRef(null)

  const loadConversations = useCallback(async () => {
    setConversationsLoading(true)
    try {
      setConversations(await repositoryService.listAssistantConversations(repoId))
    } catch (err) {
      toast.error(err.message || 'Failed to load conversations')
    } finally {
      setConversationsLoading(false)
    }
  }, [repoId, toast])

  useEffect(() => { loadConversations() }, [loadConversations])
  useEffect(() => { bottomRef.current?.scrollIntoView?.({ block: 'nearest' }) }, [active])

  const selectConversation = useCallback(async (id) => {
    setActiveId(id)
    setActiveLoading(true)
    try {
      setActive(await repositoryService.getAssistantConversation(repoId, id))
    } catch (err) {
      toast.error(err.message || 'Failed to load conversation')
    } finally {
      setActiveLoading(false)
    }
  }, [repoId, toast])

  async function deleteConversation(id, e) {
    e.stopPropagation()
    try {
      await repositoryService.deleteAssistantConversation(repoId, id)
      if (activeId === id) { setActiveId(null); setActive(null) }
      await loadConversations()
    } catch (err) {
      toast.error(err.message || 'Failed to delete conversation')
    }
  }

  async function send() {
    const message = draft.trim()
    if (!message || sending) return
    setSending(true)
    setDraft('')
    try {
      let convId = activeId
      if (!convId) {
        const conv = await repositoryService.createAssistantConversation(repoId)
        convId = conv.id
        setActiveId(convId)
      }
      const detail = await repositoryService.postAssistantMessage(repoId, convId, message, pathFilter.trim() || undefined)
      setActive(detail)
      await loadConversations()
    } catch (err) {
      toast.error(err.message || 'Failed to send message')
      setDraft(message)
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
      <div className="md:col-span-1">
        <button
          onClick={() => { setActiveId(null); setActive(null) }}
          className="w-full flex items-center justify-center gap-1.5 px-3 py-1.5 mb-2 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25"
        >
          <Plus size={12} /> New conversation
        </button>
        {conversationsLoading ? <LoadingState label="Loading conversations..." /> : (
          <div className="space-y-1 max-h-96 overflow-auto">
            {(conversations || []).length === 0 && (
              <p className="text-[11px] text-slate-600 italic px-1">No conversations yet — ask a question to start one.</p>
            )}
            {(conversations || []).map((c) => (
              <button
                key={c.id}
                onClick={() => selectConversation(c.id)}
                className={`w-full flex items-center justify-between text-left p-2 rounded-lg border text-[11px] transition-colors ${
                  activeId === c.id ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300' : 'border-white/10 bg-white/[0.02] text-slate-300 hover:border-cyan-500/30'
                }`}
              >
                <span className="truncate">{c.title || 'Untitled conversation'}</span>
                <Trash2
                  size={11}
                  className="shrink-0 ml-2 text-slate-600 hover:text-red-400"
                  onClick={(e) => deleteConversation(c.id, e)}
                />
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="md:col-span-2 flex flex-col">
        <div className="border border-white/10 rounded-lg bg-white/[0.02] p-3 max-h-96 overflow-auto space-y-3 mb-2">
          {activeLoading ? <LoadingState label="Loading conversation..." /> : !active || active.messages.length === 0 ? (
            <p className="text-xs text-slate-500 italic">
              Ask anything about this repository — e.g. "where is authentication handled" or "what does the sync service do".
              Answers cite real indexed files and symbols.
            </p>
          ) : (
            active.messages.map((m) => (
              <div key={m.id} className={m.role === 'user' ? 'text-right' : 'text-left'}>
                <div className={`inline-block max-w-[90%] text-left p-2.5 rounded-lg text-xs ${
                  m.role === 'user' ? 'bg-cyan-500/15 border border-cyan-500/30 text-cyan-100' : 'bg-white/5 border border-white/10 text-slate-300'
                }`}>
                  <p className="leading-relaxed whitespace-pre-wrap">{m.content}</p>
                  <Citations citations={m.citations} repoId={repoId} onOpenFile={onOpenFile} />
                  {m.role === 'assistant' && (
                    <p className="text-[9px] text-slate-600 mt-1">{m.provider} · confidence {m.confidence}%</p>
                  )}
                </div>
              </div>
            ))
          )}
          <div ref={bottomRef} />
        </div>

        <input
          value={pathFilter}
          onChange={(e) => setPathFilter(e.target.value)}
          placeholder="Optional: focus on one file path, e.g. app/service.py"
          className="w-full mb-2 bg-white/5 border border-white/10 rounded-lg px-3 py-1 text-[11px] text-slate-400 outline-none focus:border-cyan-500/50"
        />
        <form onSubmit={(e) => { e.preventDefault(); send() }} className="flex items-center gap-2">
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Ask a question about this repository..."
            className="flex-1 bg-white/5 border border-white/10 rounded-lg px-3 py-1.5 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
          />
          <button
            type="submit"
            disabled={sending || !draft.trim()}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25 disabled:opacity-40"
          >
            {sending ? <Loader2 size={12} className="animate-spin" /> : <Send size={12} />}
            Send
          </button>
        </form>
      </div>
    </div>
  )
}

function ArchitectureTab({ repoId, onOpenFile }) {
  const toast = useToast()
  const [arch, setArch] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    repositoryService.getAssistantArchitecture(repoId)
      .then((data) => { if (!cancelled) setArch(data) })
      .catch((err) => toast.error(err.message || 'Failed to load architecture'))
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [repoId])

  if (loading) return <LoadingState label="Explaining architecture..." />
  if (!arch) return null
  if (arch.modules.length === 0) {
    return <EmptyState title="No indexed files yet" description="Sync this repository first." />
  }

  return (
    <div className="space-y-4">
      <p className="text-xs text-slate-300 leading-relaxed">{arch.summary}</p>

      {arch.entrypoints.length > 0 && (
        <div>
          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Entrypoints</p>
          <div className="flex flex-wrap gap-1.5">
            {arch.entrypoints.map((e) => (
              <button
                key={e.path}
                onClick={() => onOpenFile(repoId, e.path, null, '')}
                className="px-2 py-1 rounded-lg bg-white/5 border border-white/10 text-[11px] font-mono text-slate-300 hover:border-cyan-500/30"
              >
                {e.path}
              </button>
            ))}
          </div>
        </div>
      )}

      <div>
        <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Modules</p>
        <div className="space-y-2">
          {arch.modules.map((m) => (
            <div key={m.name} className="p-2.5 rounded-lg border border-white/10 bg-white/[0.02]">
              <div className="flex items-center gap-2 mb-1">
                <p className="text-xs font-mono text-slate-200 font-semibold">{m.name}/</p>
                {m.entrypoint && <span className="px-1.5 py-0.5 rounded-md bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 text-[9px] font-semibold uppercase">entrypoint</span>}
                <span className="text-[10px] text-slate-500 ml-auto">{m.file_count} files · {m.total_lines.toLocaleString()} lines</span>
              </div>
              <p className="text-[10px] text-slate-500">
                {Object.entries(m.languages).map(([lang, count]) => `${lang} (${count})`).join(', ')}
              </p>
              {(m.depends_on.length > 0 || m.depended_on_by.length > 0) && (
                <div className="flex flex-wrap items-center gap-1 mt-1.5 text-[10px]">
                  {m.depends_on.length > 0 && (
                    <span className="text-slate-500">depends on: <span className="text-slate-300">{m.depends_on.join(', ')}</span></span>
                  )}
                  {m.depends_on.length > 0 && m.depended_on_by.length > 0 && <span className="text-slate-700">·</span>}
                  {m.depended_on_by.length > 0 && (
                    <span className="text-slate-500">used by: <span className="text-slate-300">{m.depended_on_by.join(', ')}</span></span>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>

      {arch.flow.length > 0 && (
        <div>
          <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Application flow</p>
          <div className="space-y-2">
            {arch.flow.map((f) => (
              <div key={f.entrypoint} className="p-2 rounded-lg border border-white/10 bg-white/[0.02] text-[11px]">
                <p className="font-mono text-cyan-300 mb-1">{f.entrypoint}</p>
                <div className="flex items-center flex-wrap gap-1 text-slate-400">
                  {f.sequence.map((p, i) => (
                    <span key={p} className="flex items-center gap-1">
                      <button onClick={() => onOpenFile(repoId, p, null, '')} className="font-mono hover:text-cyan-300 truncate max-w-[160px]">{p}</button>
                      {i < f.sequence.length - 1 && <ArrowRight size={9} className="shrink-0" />}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

function SuggestionsTab({ repoId, onOpenFile }) {
  const toast = useToast()
  const [path, setPath] = useState('')
  const [suggestions, setSuggestions] = useState(null)
  const [loading, setLoading] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const result = await repositoryService.getAssistantSuggestions(repoId, path.trim() || undefined)
      setSuggestions(result.suggestions)
    } catch (err) {
      toast.error(err.message || 'Failed to load suggestions')
    } finally {
      setLoading(false)
    }
  }, [repoId, path, toast])

  useEffect(() => { load() }, [repoId]) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div>
      <form onSubmit={(e) => { e.preventDefault(); load() }} className="flex items-center gap-2 mb-3">
        <input
          value={path}
          onChange={(e) => setPath(e.target.value)}
          placeholder="Optional: focus on one file path, e.g. app/service.py"
          className="flex-1 bg-white/5 border border-white/10 rounded-lg px-3 py-1.5 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
        />
        <button
          type="submit"
          disabled={loading}
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25 disabled:opacity-40"
        >
          {loading ? <Loader2 size={12} className="animate-spin" /> : <Sparkles size={12} />}
          Analyze
        </button>
      </form>

      {loading ? <LoadingState label="Analyzing repository..." /> : !suggestions ? null : suggestions.length === 0 ? (
        <EmptyState title="No suggestions" description="Nothing flagged for this scope." />
      ) : (
        <div className="space-y-1.5">
          {suggestions.map((s, i) => (
            <div key={i} className="p-2.5 rounded-lg border border-white/10 bg-white/[0.02]">
              <div className="flex items-center gap-2 mb-1">
                <SeverityBadge severity={s.severity} />
                <span className="text-[9px] text-slate-500 uppercase tracking-wide">{CATEGORY_LABELS[s.category] || s.category}</span>
                <p className="text-xs text-slate-200 font-medium truncate ml-1">{s.title}</p>
              </div>
              <p className="text-[11px] text-slate-500">{s.description}</p>
              {s.related_paths.length > 0 && (
                <div className="flex flex-wrap gap-1 mt-1.5">
                  {s.related_paths.map((p) => (
                    <button
                      key={p}
                      onClick={() => onOpenFile(repoId, p, null, '')}
                      className="px-1.5 py-0.5 rounded-md bg-white/5 border border-white/10 text-[10px] font-mono text-slate-400 hover:border-cyan-500/30 flex items-center gap-1"
                    >
                      <FileCode size={9} /> {p}
                    </button>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default function AssistantPanel({ repoId, onOpenFile }) {
  const [innerTab, setInnerTab] = useState('chat')

  return (
    <div>
      <div className="flex flex-wrap gap-1 mb-3">
        {INNER_TABS.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setInnerTab(tab.id)}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium transition-colors ${
              innerTab === tab.id ? 'bg-violet-500/20 text-violet-300' : 'text-slate-500 hover:bg-white/5'
            }`}
          >
            <tab.icon size={12} />
            {tab.label}
          </button>
        ))}
      </div>

      {innerTab === 'chat' && <ChatTab repoId={repoId} onOpenFile={onOpenFile} />}
      {innerTab === 'architecture' && <ArchitectureTab repoId={repoId} onOpenFile={onOpenFile} />}
      {innerTab === 'suggestions' && <SuggestionsTab repoId={repoId} onOpenFile={onOpenFile} />}
    </div>
  )
}
