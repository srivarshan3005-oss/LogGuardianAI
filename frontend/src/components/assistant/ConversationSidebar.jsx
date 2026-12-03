import { useEffect, useRef, useState } from 'react'
import { Check, Folder, FolderPlus, MoreHorizontal, Pencil, Pin, PinOff, Plus, Search, Trash2, X } from 'lucide-react'
import ConfirmDialog from './ConfirmDialog'
import { useTheme } from '../../hooks/useTheme'

function ConversationItem({ conv, active, folders, onSelect, onRename, onPin, onMove, onDelete }) {
  const [menu, setMenu] = useState(false)
  const [renaming, setRenaming] = useState(false)
  const [draft, setDraft] = useState(conv.title)
  const inputRef = useRef(null)

  useEffect(() => {
    if (renaming) inputRef.current?.select()
  }, [renaming])

  function commitRename() {
    const t = draft.trim()
    setRenaming(false)
    if (t && t !== conv.title) onRename(conv.id, t)
    else setDraft(conv.title)
  }

  return (
    <li className="relative">
      {renaming ? (
        <input ref={inputRef} value={draft} maxLength={200} aria-label={`Rename conversation ${conv.title}`}
          onChange={(e) => setDraft(e.target.value)} onBlur={commitRename}
          onKeyDown={(e) => {
            if (e.key === 'Enter') commitRename()
            if (e.key === 'Escape') { setRenaming(false); setDraft(conv.title) }
          }}
          className="w-full rounded-lg border border-cyan-500/50 bg-transparent px-2 py-2 text-sm outline-none" />
      ) : (
        <div className={`flex items-center rounded-lg ${active ? 'bg-cyan-500/15 text-cyan-300' : 'hover:bg-slate-500/10'}`}>
          <button type="button" onClick={() => onSelect(conv.id)} aria-current={active ? 'page' : undefined}
            className="flex min-w-0 flex-1 items-center gap-1.5 rounded-lg px-2 py-2 text-left text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400">
            {conv.pinned && <Pin size={12} className="shrink-0 text-cyan-400" aria-label="Pinned" />}
            <span className="truncate">{conv.title}</span>
          </button>
          <button type="button" onClick={() => setMenu((m) => !m)} aria-label={`Options for ${conv.title}`} aria-expanded={menu}
            className="mr-1 rounded p-1 text-slate-500 hover:bg-slate-500/20 hover:text-slate-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400">
            <MoreHorizontal size={16} aria-hidden="true" />
          </button>
        </div>
      )}
      {menu && !renaming && (
        <div className="mx-1 mb-1 mt-1 space-y-1 rounded-lg border border-white/10 bg-slate-500/10 p-2 text-sm">
          <button type="button" className="flex w-full items-center gap-2 rounded px-2 py-1 hover:bg-slate-500/20"
            onClick={() => { setMenu(false); setDraft(conv.title); setRenaming(true) }}>
            <Pencil size={14} aria-hidden="true" /> Rename
          </button>
          <button type="button" className="flex w-full items-center gap-2 rounded px-2 py-1 hover:bg-slate-500/20"
            onClick={() => { setMenu(false); onPin(conv.id, !conv.pinned) }}>
            {conv.pinned ? <PinOff size={14} aria-hidden="true" /> : <Pin size={14} aria-hidden="true" />} {conv.pinned ? 'Unpin' : 'Pin'}
          </button>
          <label className="flex items-center gap-2 px-2 py-1">
            <Folder size={14} aria-hidden="true" />
            <span className="sr-only">Move {conv.title} to folder</span>
            <select value={conv.folder_id || ''} aria-label={`Move ${conv.title} to folder`}
              onChange={(e) => { setMenu(false); onMove(conv.id, e.target.value || null) }}
              className="min-w-0 flex-1 rounded border border-white/10 bg-transparent px-1 py-0.5 text-xs">
              <option value="">No folder</option>
              {folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </select>
          </label>
          <button type="button" className="flex w-full items-center gap-2 rounded px-2 py-1 text-red-400 hover:bg-red-500/10"
            onClick={() => { setMenu(false); onDelete(conv) }}>
            <Trash2 size={14} aria-hidden="true" /> Delete
          </button>
        </div>
      )}
    </li>
  )
}

function FolderManager({ folders, onCreate, onRename, onDelete }) {
  const [name, setName] = useState('')
  const [editingId, setEditingId] = useState(null)
  const [draft, setDraft] = useState('')

  return (
    <div className="space-y-2 rounded-lg border border-white/10 bg-slate-500/10 p-2 text-sm">
      <form onSubmit={(e) => { e.preventDefault(); if (name.trim()) { onCreate(name.trim()); setName('') } }} className="flex gap-1">
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder="New folder name" aria-label="New folder name"
          className="min-w-0 flex-1 rounded border border-white/10 bg-transparent px-2 py-1 text-sm outline-none focus:border-cyan-500/60" />
        <button type="submit" disabled={!name.trim()} className="rounded bg-cyan-700 px-2 text-white disabled:opacity-40" aria-label="Create folder"><Plus size={14} aria-hidden="true" /></button>
      </form>
      {folders.length === 0 && <p className="px-1 text-xs text-slate-500">No folders yet.</p>}
      <ul className="space-y-1">
        {folders.map((f) => (
          <li key={f.id} className="flex items-center gap-1">
            {editingId === f.id ? (
              <>
                <input value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={80} aria-label={`Rename folder ${f.name}`}
                  className="min-w-0 flex-1 rounded border border-cyan-500/50 bg-transparent px-1 py-0.5 text-sm outline-none" />
                <button type="button" aria-label="Save folder name" onClick={() => { if (draft.trim()) onRename(f.id, draft.trim()); setEditingId(null) }}><Check size={14} aria-hidden="true" /></button>
                <button type="button" aria-label="Cancel renaming" onClick={() => setEditingId(null)}><X size={14} aria-hidden="true" /></button>
              </>
            ) : (
              <>
                <span className="flex-1 truncate">{f.name}</span>
                <button type="button" aria-label={`Rename folder ${f.name}`} onClick={() => { setEditingId(f.id); setDraft(f.name) }} className="text-slate-500 hover:text-slate-200"><Pencil size={13} aria-hidden="true" /></button>
                <button type="button" aria-label={`Delete folder ${f.name}`} onClick={() => onDelete(f)} className="text-slate-500 hover:text-red-400"><Trash2 size={13} aria-hidden="true" /></button>
              </>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}

export default function ConversationSidebar({
  conversations, total, folders, activeId, loading, error, search, onSearchChange, folderFilter, onFolderFilterChange,
  onNew, onSelect, onRename, onPin, onMove, onDelete, onCreateFolder, onRenameFolder, onDeleteFolder, onLoadMore, onClose,
}) {
  const { theme } = useTheme()
  const dark = theme === 'dark'
  const [pendingDelete, setPendingDelete] = useState(null)
  const [pendingFolderDelete, setPendingFolderDelete] = useState(null)
  const [showFolders, setShowFolders] = useState(false)

  return (
    <nav aria-label="Conversations" className={`flex h-full w-full flex-col border-r ${dark ? 'border-white/10 bg-[#0B1220]' : 'border-slate-200 bg-slate-50'}`}>
      <div className="space-y-2 p-3">
        <div className="flex items-center gap-2">
          <button type="button" onClick={onNew}
            className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-cyan-700 to-indigo-700 px-3 py-2 text-sm font-semibold text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300">
            <Plus size={16} aria-hidden="true" /> New conversation
          </button>
          {onClose && (
            <button type="button" onClick={onClose} aria-label="Close conversation list" className="rounded-lg p-2 text-slate-400 hover:bg-slate-500/20 md:hidden"><X size={18} aria-hidden="true" /></button>
          )}
        </div>
        <div className={`flex items-center gap-2 rounded-lg border px-2 ${dark ? 'border-white/10' : 'border-slate-300 bg-white'}`}>
          <Search size={14} className="text-slate-500" aria-hidden="true" />
          <input type="search" value={search} onChange={(e) => onSearchChange(e.target.value)} placeholder="Search conversations" aria-label="Search conversations" maxLength={200}
            className="w-full bg-transparent py-1.5 text-sm outline-none placeholder:text-slate-500" />
        </div>
        <div className="flex items-center gap-1">
          <select value={folderFilter} onChange={(e) => onFolderFilterChange(e.target.value)} aria-label="Filter by folder"
            className={`min-w-0 flex-1 rounded-lg border bg-transparent px-2 py-1.5 text-xs ${dark ? 'border-white/10' : 'border-slate-300'}`}>
            <option value="all">All conversations</option>
            <option value="unfiled">No folder</option>
            {folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </select>
          <button type="button" onClick={() => setShowFolders((s) => !s)} aria-label="Manage folders" aria-expanded={showFolders}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-500/20 hover:text-slate-100"><FolderPlus size={16} aria-hidden="true" /></button>
        </div>
        {showFolders && <FolderManager folders={folders} onCreate={onCreateFolder} onRename={onRenameFolder} onDelete={setPendingFolderDelete} />}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {error && <p role="alert" className="px-2 py-2 text-sm text-red-400">{error}</p>}
        {!error && loading && conversations.length === 0 && <p className="px-2 py-2 text-sm text-slate-500">Loading conversations…</p>}
        {!error && !loading && conversations.length === 0 && (
          <p className="px-2 py-4 text-center text-sm text-slate-500">{search ? 'No conversations match your search.' : 'No conversations yet. Start one above.'}</p>
        )}
        <ul className="space-y-0.5">
          {conversations.map((c) => (
            <ConversationItem key={c.id} conv={c} active={c.id === activeId} folders={folders}
              onSelect={onSelect} onRename={onRename} onPin={onPin} onMove={onMove} onDelete={setPendingDelete} />
          ))}
        </ul>
        {conversations.length < total && (
          <button type="button" onClick={onLoadMore} className="mt-2 w-full rounded-lg py-2 text-xs text-cyan-400 hover:bg-slate-500/10">Load more ({total - conversations.length} more)</button>
        )}
      </div>

      <ConfirmDialog open={!!pendingDelete} title="Delete this conversation?"
        message={pendingDelete ? `“${pendingDelete.title}” and all of its messages will be permanently deleted. This can't be undone.` : ''}
        onCancel={() => setPendingDelete(null)} onConfirm={() => { onDelete(pendingDelete); setPendingDelete(null) }} />
      <ConfirmDialog open={!!pendingFolderDelete} title="Delete this folder?"
        message={pendingFolderDelete ? `The folder “${pendingFolderDelete.name}” will be deleted. Its conversations are kept and move to “No folder”.` : ''}
        onCancel={() => setPendingFolderDelete(null)} onConfirm={() => { onDeleteFolder(pendingFolderDelete); setPendingFolderDelete(null) }} />
    </nav>
  )
}
