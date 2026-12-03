import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Download, ImagePlus, Loader2, Menu, Search, ServerCog, Upload } from 'lucide-react'
import ConversationSidebar from '../components/assistant/ConversationSidebar'
import AttachmentPreviewDialog from '../components/assistant/AttachmentPreviewDialog'
import Composer from '../components/assistant/Composer'
import EmptyChat from '../components/assistant/EmptyChat'
import MessageBubble from '../components/assistant/MessageBubble'
import ModelSelector from '../components/assistant/ModelSelector'
import ProviderStatusDialog from '../components/assistant/ProviderStatusDialog'
import { useAttachments } from '../hooks/useAttachments'
import { useConversationChat } from '../hooks/useConversationChat'
import { useTheme } from '../hooks/useTheme'
import apiClient from '../api/apiClient'
import { useToast } from '../hooks/useToast'
import {
  createFolder, deleteConversation, deleteFolder, getChatModels, listConversations, listFolders, renameFolder, updateConversation, searchConversationAttachments,
} from '../services/chatService'

const SELECTION_KEY = 'lg_chat_selection'
const DEFAULT_SELECTION = { provider: 'auto', model: '', fallback: false }
const PAGE_SIZE = 50

function loadSelection() {
  try {
    const parsed = JSON.parse(localStorage.getItem(SELECTION_KEY))
    if (parsed && typeof parsed.provider === 'string') return { ...DEFAULT_SELECTION, ...parsed }
  } catch {
    // ignore corrupt/unavailable storage
  }
  return DEFAULT_SELECTION
}

export default function AssistantPage() {
  const { conversationId: routeId } = useParams()
  const navigate = useNavigate()
  const toast = useToast()
  const { theme } = useTheme()
  const dark = theme === 'dark'

  // ----- sidebar data -----
  const [conversations, setConversations] = useState([])
  const [total, setTotal] = useState(0)
  const [listLoading, setListLoading] = useState(true)
  const [listError, setListError] = useState(null)
  const [folders, setFolders] = useState([])
  const [search, setSearch] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [folderFilter, setFolderFilter] = useState('all')
  const [sidebarOpen, setSidebarOpen] = useState(false)

  // ----- model catalog / selection -----
  const [catalog, setCatalog] = useState(null)
  const [selection, setSelection] = useState(loadSelection)
  const [statusOpen, setStatusOpen] = useState(false)
  const [draft, setDraft] = useState('')
  const [preview, setPreview] = useState(null)
  const [conversationSummary, setConversationSummary] = useState(null)
  const [documentSearchOpen, setDocumentSearchOpen] = useState(false)
  const [documentQuery, setDocumentQuery] = useState('')
  const [documentHits, setDocumentHits] = useState(null)
  const [documentSearchBusy, setDocumentSearchBusy] = useState(false)
  const [documentSearchError, setDocumentSearchError] = useState(null)
  const [dragging, setDragging] = useState(false)
  const [imagePanelOpen, setImagePanelOpen] = useState(false)
  const [imagePrompt, setImagePrompt] = useState('')
  const [imageBusy, setImageBusy] = useState(false)
  const [imageError, setImageError] = useState('')
  const [generatedImageUrl, setGeneratedImageUrl] = useState('')
  const [exportBusy, setExportBusy] = useState(false)
  const [exportFormat, setExportFormat] = useState('md')
  const [multimodalCaps, setMultimodalCaps] = useState(null)

  const listSeq = useRef(0)
  const filtersRef = useRef({})
  filtersRef.current = { q: debouncedSearch, folderFilter }

  const fetchList = useCallback(async ({ append = false } = {}) => {
    const seq = ++listSeq.current
    const { q, folderFilter: ff } = filtersRef.current
    setListLoading(true)
    try {
      const res = await listConversations({
        q, folderId: ff !== 'all' && ff !== 'unfiled' ? ff : undefined, unfiled: ff === 'unfiled',
        limit: PAGE_SIZE, offset: append ? filtersRef.current.count || 0 : 0,
      })
      if (seq !== listSeq.current) return // a newer request superseded this one
      setConversations((prev) => (append ? [...prev, ...res.items] : res.items))
      setTotal(res.total)
      setListError(null)
    } catch (err) {
      if (seq === listSeq.current) setListError(err?.message || 'Could not load conversations.')
    } finally {
      if (seq === listSeq.current) setListLoading(false)
    }
  }, [])
  filtersRef.current.count = conversations.length

  useEffect(() => {
    let active = true
    apiClient.get('/multimodal/capabilities').then(({ data }) => { if (active) setMultimodalCaps(data) }).catch(() => { if (active) setMultimodalCaps(null) })
    return () => { active = false }
  }, [])

  const chat = useConversationChat({
    onConversationChanged: () => fetchList(),
  })

  const attachments = useAttachments({ ensureConversation: chat.ensureConversation })

  useEffect(() => () => { if (generatedImageUrl) URL.revokeObjectURL(generatedImageUrl) }, [generatedImageUrl])

  async function createImage(event) {
    event.preventDefault()
    if (!chat.conversationId || !imagePrompt.trim()) return
    setImageBusy(true); setImageError(''); setGeneratedImageUrl('')
    try {
      const { data } = await apiClient.post('/multimodal/images/generate', { conversation_id: chat.conversationId, prompt: imagePrompt.trim() }, { timeout: 240000 })
      const file = await apiClient.get(data.url, { responseType: 'blob' })
      setGeneratedImageUrl(URL.createObjectURL(file.data))
    } catch (error) { setImageError(error?.response?.data?.detail || error?.message || 'Image generation is unavailable.') }
    finally { setImageBusy(false) }
  }

  async function exportConversation() {
    if (!chat.conversationId || !messages.length) return
    setExportBusy(true)
    try {
      const transcript = messages.map((m) => ({ role: m.role, content: m.content }))
      const markdown = transcript.map((m) => `## ${m.role === 'user' ? 'You' : 'LogGuardian AI'}\n\n${m.content}`).join('\n\n---\n\n')
      const csvCell = (value) => `"${String(value).replaceAll('"', '""')}"`
      const content = exportFormat === 'json' ? JSON.stringify({ title: chat.title, messages: transcript }, null, 2)
        : exportFormat === 'csv' || exportFormat === 'xlsx' ? [['role', 'content'], ...transcript.map((m) => [m.role, m.content])].map((row) => row.map(csvCell).join(',')).join('\n')
          : exportFormat === 'txt' ? transcript.map((m) => `${m.role.toUpperCase()}\n${m.content}`).join('\n\n') : markdown
      const { data } = await apiClient.post('/multimodal/files', { conversation_id: chat.conversationId, filename: 'logguardian-conversation', format: exportFormat, content })
      const file = await apiClient.get(data.url, { responseType: 'blob' })
      const objectUrl = URL.createObjectURL(file.data)
      const anchor = document.createElement('a'); anchor.href = objectUrl; anchor.download = data.filename; anchor.click()
      URL.revokeObjectURL(objectUrl)
      toast.success?.('Conversation export created.')
    } catch (error) { toast.error?.(error?.response?.data?.detail || 'Could not create conversation export.') }
    finally { setExportBusy(false) }
  }

  async function searchAllDocuments(event) {
    event.preventDefault()
    if (!chat.conversationId || !documentQuery.trim()) return
    setDocumentSearchBusy(true); setDocumentSearchError(null)
    try { setDocumentHits(await searchConversationAttachments(chat.conversationId, documentQuery.trim(), 20)) }
    catch (error) { setDocumentSearchError(error?.message || 'Document search failed.') }
    finally { setDocumentSearchBusy(false) }
  }

  useEffect(() => {
    if (chat.streaming && 'speechSynthesis' in window) window.speechSynthesis.cancel()
  }, [chat.streaming])

  useEffect(() => {
    let active = true
    setConversationSummary(null)
    if (chat.conversationId) {
      apiClient.get(`/conversations/${chat.conversationId}/summary`)
        .then(({ data }) => { if (active && data.available) setConversationSummary(data) })
        .catch(() => { if (active) setConversationSummary(null) })
    }
    return () => { active = false }
  }, [chat.conversationId, chat.messages.length])

  // debounce search
  useEffect(() => {
    const t = setTimeout(() => setDebouncedSearch(search.trim()), 300)
    return () => clearTimeout(t)
  }, [search])

  useEffect(() => {
    fetchList()
  }, [fetchList, debouncedSearch, folderFilter])

  useEffect(() => {
    listFolders().then(setFolders).catch(() => setFolders([]))
    getChatModels().then(setCatalog).catch(() => setCatalog(null))
  }, [])

  useEffect(() => {
    try {
      localStorage.setItem(SELECTION_KEY, JSON.stringify(selection))
    } catch {
      // storage unavailable: selection just won't persist
    }
  }, [selection])

  // Keep the open conversation in sync with the URL.
  const prevRoute = useRef(undefined)
  const { load, reset } = chat
  useEffect(() => {
    if (routeId && routeId !== chat.conversationId) load(routeId)
    if (!routeId && prevRoute.current) reset()
    prevRoute.current = routeId
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [routeId])

  // ----- auto-scroll (only while the reader is at the bottom) -----
  const scroller = useRef(null)
  const stick = useRef(true)
  useEffect(() => {
    const el = scroller.current
    if (el && stick.current) el.scrollTop = el.scrollHeight
  }, [chat.messages.length, chat.streamText, chat.streaming])
  const onScroll = () => {
    const el = scroller.current
    if (el) stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
  }

  const apiSelection = useMemo(() => {
    const s = {}
    if (selection.provider !== 'auto') {
      s.provider = selection.provider
      if (selection.model) s.model = selection.model
      if (selection.fallback) s.fallback = true
    }
    return s
  }, [selection])

  const noProvider = catalog && !catalog.providers.some((p) => p.available)
  const providerWarning = noProvider
    ? 'No AI provider is available. Enable a local model (Ollama) or add an API key on the server — see docs/AI_PROVIDERS.md.'
    : null

  // ----- actions -----
  const handleSend = async (text) => {
    stick.current = true
    const ok = await chat.send(text, apiSelection, attachments.ready)
    if (ok) attachments.clear()      // the files now belong to the sent message
    return ok
  }

  const openConversation = (id) => {
    attachments.discard()
    setSidebarOpen(false)
    navigate(`/assistant/${id}`)
  }
  const newConversation = () => {
    attachments.discard()
    setSidebarOpen(false)
    chat.reset()
    prevRoute.current = undefined
    navigate('/assistant')
  }

  // chat.send creates a conversation lazily; reflect that in the URL once it exists.
  useEffect(() => {
    if (chat.conversationId && !routeId) navigate(`/assistant/${chat.conversationId}`, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chat.conversationId])

  const patchLocal = (id, patch) => setConversations((prev) => prev.map((c) => (c.id === id ? { ...c, ...patch } : c)))

  const handleRename = async (id, title) => {
    try {
      const updated = await updateConversation(id, { title })
      patchLocal(id, updated)
    } catch (err) { toast.error(err?.message || 'Could not rename the conversation.') }
  }
  const handlePin = async (id, pinned) => {
    try { await updateConversation(id, { pinned }); fetchList() } catch (err) { toast.error(err?.message || 'Could not update the conversation.') }
  }
  const handleMove = async (id, folderId) => {
    try { await updateConversation(id, { folder_id: folderId }); fetchList() } catch (err) { toast.error(err?.message || 'Could not move the conversation.') }
  }
  const handleDelete = async (conv) => {
    try {
      await deleteConversation(conv.id)
      setConversations((prev) => prev.filter((c) => c.id !== conv.id))
      setTotal((t) => Math.max(0, t - 1))
      if (conv.id === chat.conversationId) newConversation()
      toast.success('Conversation deleted.')
    } catch (err) { toast.error(err?.message || 'Could not delete the conversation.') }
  }
  const handleCreateFolder = async (name) => {
    try { const f = await createFolder(name); setFolders((p) => [...p, f].sort((a, b) => a.name.localeCompare(b.name))) } catch (err) { toast.error(err?.message || 'Could not create the folder.') }
  }
  const handleRenameFolder = async (id, name) => {
    try { const f = await renameFolder(id, name); setFolders((p) => p.map((x) => (x.id === id ? f : x))) } catch (err) { toast.error(err?.message || 'Could not rename the folder.') }
  }
  const handleDeleteFolder = async (folder) => {
    try {
      await deleteFolder(folder.id)
      setFolders((p) => p.filter((x) => x.id !== folder.id))
      if (folderFilter === folder.id) setFolderFilter('all')
      fetchList()
    } catch (err) { toast.error(err?.message || 'Could not delete the folder.') }
  }

  // Drag & drop files anywhere over the chat area.
  const hasFiles = (e) => Array.from(e.dataTransfer?.types || []).includes('Files')
  const dragHandlers = {
    onDragEnter: (e) => { if (hasFiles(e)) { e.preventDefault(); setDragging(true) } },
    onDragOver: (e) => { if (hasFiles(e)) e.preventDefault() },
    onDragLeave: (e) => { if (!e.currentTarget.contains(e.relatedTarget)) setDragging(false) },
    onDrop: (e) => {
      if (!hasFiles(e)) return
      e.preventDefault()
      setDragging(false)
      attachments.addFiles(e.dataTransfer.files)
    },
  }

  const { messages } = chat
  const lastIdx = messages.length - 1
  const showEmpty = !chat.loading && !chat.loadError && messages.length === 0 && !chat.streaming
  const errorNeedsProviders = chat.error && ['not_configured', 'blocked', 'auth', 'model_not_found'].includes(chat.error.kind)

  const sidebar = (
    <ConversationSidebar
      conversations={conversations} total={total} folders={folders} activeId={chat.conversationId} loading={listLoading} error={listError}
      search={search} onSearchChange={setSearch} folderFilter={folderFilter} onFolderFilterChange={setFolderFilter}
      onNew={newConversation} onSelect={openConversation} onRename={handleRename} onPin={handlePin} onMove={handleMove} onDelete={handleDelete}
      onCreateFolder={handleCreateFolder} onRenameFolder={handleRenameFolder} onDeleteFolder={handleDeleteFolder}
      onLoadMore={() => fetchList({ append: true })} onClose={() => setSidebarOpen(false)}
    />
  )

  return (
    <div className={`-m-6 flex h-[calc(100vh-4rem)] overflow-hidden ${dark ? 'text-slate-100' : 'text-slate-900'}`}>
      <div className="hidden w-72 shrink-0 md:block">{sidebar}</div>
      {sidebarOpen && (
        <div className="fixed inset-0 z-40 md:hidden">
          <div className="absolute inset-0 bg-black/50" onClick={() => setSidebarOpen(false)} aria-hidden="true" />
          <div className="absolute inset-y-0 left-0 w-72 max-w-[85vw]">{sidebar}</div>
        </div>
      )}

      <section className="relative flex min-w-0 flex-1 flex-col" aria-label="Chat" {...dragHandlers}>
        {dragging && (
          <div className="pointer-events-none absolute inset-0 z-30 flex items-center justify-center border-2 border-dashed border-cyan-400 bg-cyan-500/10 text-cyan-300" data-testid="drop-overlay">
            <p className="flex items-center gap-2 text-lg font-semibold"><Upload size={22} aria-hidden="true" />Drop files to attach</p>
          </div>
        )}
        <div className={`flex flex-wrap items-center gap-3 border-b px-3 py-2 ${dark ? 'border-white/10' : 'border-slate-200'}`}>
          <button type="button" onClick={() => setSidebarOpen(true)} aria-label="Open conversation list" className="rounded-lg p-2 hover:bg-slate-500/20 md:hidden">
            <Menu size={18} aria-hidden="true" />
          </button>
          <h1 className="min-w-0 max-w-[40%] truncate text-sm font-semibold">{chat.title || 'New conversation'}</h1>
          {conversationSummary && <details className="relative text-xs">
            <summary className="cursor-pointer list-none rounded-lg border border-cyan-500/30 px-2 py-1 text-cyan-300">Older context summarized · {conversationSummary.covered_count}</summary>
            <div className={`absolute left-0 top-8 z-20 max-h-64 w-80 max-w-[80vw] overflow-auto rounded-xl border p-3 shadow-xl ${dark ? 'border-white/10 bg-slate-900 text-slate-300' : 'border-slate-200 bg-white text-slate-700'}`}>
              <p className="mb-2 font-semibold">Historical context summary</p><p className="whitespace-pre-wrap text-[11px]">{conversationSummary.content}</p>
            </div>
          </details>}
          <div className="ml-auto flex flex-wrap items-center gap-2">
            {chat.conversationId && <button type="button" onClick={() => setDocumentSearchOpen((open) => !open)} aria-expanded={documentSearchOpen}
              className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 px-2 py-1.5 text-xs hover:bg-slate-500/15"><Search size={14} aria-hidden="true" /> Search files</button>}
            {chat.conversationId && <button type="button" onClick={() => setImagePanelOpen((open) => !open)} aria-expanded={imagePanelOpen}
              className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 px-2 py-1.5 text-xs hover:bg-slate-500/15"><ImagePlus size={14} aria-hidden="true" /> Create image</button>}
            {chat.conversationId && messages.length > 0 && <><select aria-label="Conversation export format" value={exportFormat} onChange={(event) => setExportFormat(event.target.value)} className={`rounded-lg border px-2 py-1.5 text-xs ${dark ? 'border-white/15 bg-slate-900' : 'border-slate-300 bg-white'}`}><option value="md">Markdown</option><option value="txt">Text</option><option value="pdf">PDF</option><option value="docx">DOCX</option><option value="xlsx">XLSX</option><option value="csv">CSV</option><option value="json">JSON</option><option value="pptx">PPTX</option></select><button type="button" onClick={exportConversation} disabled={exportBusy}
              className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 px-2 py-1.5 text-xs hover:bg-slate-500/15 disabled:opacity-40"><Download size={14} aria-hidden="true" /> {exportBusy ? 'Exporting…' : 'Export'}</button></>}
            <ModelSelector catalog={catalog} value={selection} onChange={setSelection} />
            <span className="text-[10px] text-slate-500" title="Vision capability is based on the server's conservative model allow-list">
              {multimodalCaps ? (multimodalCaps.verified_vision_models?.some((item) => (selection.provider === 'auto' || item.provider === selection.provider) && (!selection.model || item.model === selection.model)) ? 'Vision available' : 'Vision not verified') : 'Media status unavailable'}
            </span>
            <button type="button" onClick={() => setStatusOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 px-2 py-1.5 text-xs hover:bg-slate-500/15">
              <ServerCog size={14} aria-hidden="true" /> Providers
            </button>
          </div>
        </div>

        {imagePanelOpen && <section className={`border-b px-4 py-3 ${dark ? 'border-white/10 bg-slate-900/40' : 'border-slate-200 bg-slate-50'}`} aria-label="Image generation">
          <form onSubmit={createImage} className="mx-auto flex max-w-3xl flex-wrap gap-2">
            <input value={imagePrompt} onChange={(event) => setImagePrompt(event.target.value)} maxLength={4000} aria-label="Image generation prompt" placeholder="Describe the image to generate…" className={`min-w-0 flex-1 rounded-lg border bg-transparent px-3 py-2 text-sm ${dark ? 'border-white/15' : 'border-slate-300'}`} />
            <button type="submit" disabled={!imagePrompt.trim() || imageBusy || !chat.conversationId} className="rounded-lg bg-cyan-700 px-3 py-2 text-sm text-white disabled:opacity-40">{imageBusy ? 'Generating…' : 'Generate'}</button>
          </form>
          <p className="mx-auto mt-1 max-w-3xl text-[11px] text-slate-500">{multimodalCaps?.image_generation?.available ? 'Configured OpenAI image generation is available.' : 'Image generation is not currently configured or permitted.'} This explicit action may incur provider charges and requires organization external-AI consent; no paid fallback is used.</p>
          {imageError && <p role="alert" className="mx-auto mt-2 max-w-3xl text-xs text-red-400">{imageError}</p>}
          {generatedImageUrl && <div className="mx-auto mt-3 max-w-3xl"><img src={generatedImageUrl} alt="AI-generated image" className="max-h-72 rounded-xl border border-white/10" /><a href={generatedImageUrl} download="logguardian-generated.png" className="mt-2 inline-block text-xs text-cyan-500 underline">Download generated image</a></div>}
        </section>}

        {documentSearchOpen && <section className={`border-b px-4 py-3 ${dark ? 'border-white/10 bg-slate-900/40' : 'border-slate-200 bg-slate-50'}`} aria-label="Search across conversation files">
          <form onSubmit={searchAllDocuments} className="mx-auto flex max-w-3xl gap-2">
            <input value={documentQuery} onChange={(event) => setDocumentQuery(event.target.value)} maxLength={200} aria-label="Search all attached documents" placeholder="Search across all attached documents…" className={`min-w-0 flex-1 rounded-lg border bg-transparent px-3 py-2 text-sm ${dark ? 'border-white/15' : 'border-slate-300'}`} />
            <button type="submit" disabled={!documentQuery.trim() || documentSearchBusy} className="rounded-lg bg-cyan-700 px-3 py-2 text-sm text-white disabled:opacity-40">{documentSearchBusy ? 'Searching…' : 'Search'}</button>
          </form>
          {documentSearchError && <p role="alert" className="mx-auto mt-2 max-w-3xl text-xs text-red-400">{documentSearchError}</p>}
          {documentHits && <ul className="mx-auto mt-2 max-h-48 max-w-3xl space-y-2 overflow-auto text-xs" aria-label="Document search results">{documentHits.map((hit, index) => <li key={`${hit.source}-${hit.label}-${index}`} className="rounded-lg border border-white/10 p-2"><p className="font-semibold text-cyan-500">{hit.source || 'Source unavailable'} · {hit.label || (hit.start_line ? `lines ${hit.start_line}–${hit.end_line}` : 'document match')}</p><p className="mt-1 text-slate-500">{hit.snippet}</p></li>)}{documentHits.length === 0 && <li className="text-slate-500">No matches in the attached documents.</li>}</ul>}
        </section>}

        <div ref={scroller} onScroll={onScroll} role="log" aria-live="polite" aria-relevant="additions text" aria-busy={chat.streaming} aria-label="Conversation"
          className="min-h-0 flex-1 overflow-y-auto py-2">
          {chat.loading && (
            <div className="flex h-full items-center justify-center text-sm text-slate-500" role="status"><Loader2 className="mr-2 animate-spin" size={16} aria-hidden="true" />Loading conversation…</div>
          )}
          {chat.loadError && (
            <div className="mx-auto mt-10 max-w-md text-center" role="alert">
              <p className="text-sm text-red-400">{chat.loadError}</p>
              <button type="button" onClick={newConversation} className="mt-3 rounded-lg bg-cyan-700 px-3 py-1.5 text-sm text-white">Start a new conversation</button>
            </div>
          )}
          {showEmpty && <EmptyChat onPick={setDraft} providerWarning={providerWarning} />}

          {messages.map((m, i) => (
            <MessageBubble key={m.id} message={m} busy={chat.streaming} conversationId={chat.conversationId}
              isLastAssistant={i === lastIdx && m.role === 'assistant'}
              onEdit={m.role === 'user' ? (id, text) => chat.edit(id, text, apiSelection) : undefined}
              onRegenerate={() => chat.regenerate(apiSelection)}
              onOpenAttachment={(id, name) => setPreview({ id, name })} />
          ))}

          {chat.streaming && (
            chat.streamText ? (
              <>
                <MessageBubble message={{ id: 'streaming', role: 'assistant', content: chat.streamText }} streaming />
                {chat.activeProvider && <p className="mx-auto max-w-3xl px-14 text-[11px] text-slate-500">via {chat.activeProvider.provider} · {chat.activeProvider.model}</p>}
              </>
            ) : (
              <div className="mx-auto max-w-3xl px-14 py-3 text-sm text-slate-500" role="status">
                <Loader2 className="mr-2 inline animate-spin" size={14} aria-hidden="true" />
                {chat.activeProvider ? `Waiting for ${chat.activeProvider.provider} · ${chat.activeProvider.model}…` : 'Starting…'}
              </div>
            )
          )}
          {chat.streaming && chat.notices.map((n, i) => <p key={i} className="mx-auto max-w-3xl px-14 text-xs text-amber-500">{n}</p>)}
        </div>

        {chat.error && (
          <div role="alert" className="mx-auto mb-2 flex w-full max-w-3xl flex-wrap items-center gap-2 rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-300">
            <span className="min-w-0 flex-1">{chat.error.message}</span>
            {errorNeedsProviders && <button type="button" onClick={() => setStatusOpen(true)} className="rounded-lg border border-red-400/40 px-2 py-1 text-xs hover:bg-red-500/20">Provider status</button>}
            {chat.conversationId && messages.length > 0 && chat.error.kind !== 'busy' && (
              <button type="button" onClick={() => chat.regenerate(apiSelection)} className="rounded-lg border border-red-400/40 px-2 py-1 text-xs hover:bg-red-500/20">Try again</button>
            )}
            <button type="button" onClick={chat.dismissError} className="rounded-lg px-2 py-1 text-xs hover:bg-red-500/20">Dismiss</button>
          </div>
        )}

        <Composer onSend={handleSend} onStop={chat.stop} streaming={chat.streaming} initialValue={draft} ensureConversation={chat.ensureConversation}
          attachments={attachments} onOpenAttachment={(id, name) => setPreview({ id, name })} />
      </section>

      <AttachmentPreviewDialog attachmentId={preview?.id} filename={preview?.name} onClose={() => setPreview(null)} />
      <ProviderStatusDialog open={statusOpen} catalog={catalog} onClose={() => setStatusOpen(false)} />
    </div>
  )
}
