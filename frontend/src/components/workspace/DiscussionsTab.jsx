import { useState, useEffect, useCallback } from 'react'
import { MessageSquare, Plus, Loader2, CheckCircle2, RotateCcw, Pencil, Trash2, ArrowLeft, FileCode } from 'lucide-react'
import Card from '../Card'
import LoadingState from '../LoadingState'
import ErrorState from '../ErrorState'
import EmptyState from '../EmptyState'
import * as workspaceService from '../../services/workspaceService'
import { formatDateTime } from '../../utils/formatters'
import { useToast } from '../../hooks/useToast'
import { useAuth } from '../../hooks/useAuth'

function DiscussionThread({ workspaceId, discussionId, onBack, onChanged }) {
  const [discussion, setDiscussion] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [replyBody, setReplyBody] = useState('')
  const [sending, setSending] = useState(false)
  const [editingId, setEditingId] = useState(null)
  const [editValue, setEditValue] = useState('')
  const toast = useToast()
  const { user } = useAuth()

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setDiscussion(await workspaceService.getDiscussion(workspaceId, discussionId))
    } catch (err) {
      setError(err.message || 'Failed to load discussion')
    } finally {
      setLoading(false)
    }
  }, [workspaceId, discussionId])

  useEffect(() => { load() }, [load])

  const handleReply = async (e) => {
    e.preventDefault()
    if (!replyBody.trim()) return
    setSending(true)
    try {
      await workspaceService.replyToDiscussion(workspaceId, discussionId, replyBody.trim())
      setReplyBody('')
      await load()
    } catch (err) {
      toast.error(err.message || 'Failed to post reply')
    } finally {
      setSending(false)
    }
  }

  const handleEditSubmit = async (replyId) => {
    if (!editValue.trim()) return
    try {
      await workspaceService.editReply(workspaceId, discussionId, replyId, editValue.trim())
      setEditingId(null)
      await load()
    } catch (err) {
      toast.error(err.message || 'Failed to edit reply')
    }
  }

  const handleDelete = async (replyId) => {
    if (!window.confirm('Delete this message?')) return
    try {
      await workspaceService.deleteReply(workspaceId, discussionId, replyId)
      await load()
    } catch (err) {
      toast.error(err.message || 'Failed to delete reply')
    }
  }

  const toggleResolve = async () => {
    try {
      if (discussion.status === 'open') {
        await workspaceService.resolveDiscussion(workspaceId, discussionId)
      } else {
        await workspaceService.reopenDiscussion(workspaceId, discussionId)
      }
      await load()
      onChanged?.()
    } catch (err) {
      toast.error(err.message || 'Failed to update discussion status')
    }
  }

  if (loading) return <LoadingState label="Loading discussion..." />
  if (error) return <ErrorState message={error} onRetry={load} />
  if (!discussion) return null

  return (
    <div className="space-y-4">
      <button onClick={onBack} className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-200">
        <ArrowLeft size={13} /> Back to discussions
      </button>

      <Card className="p-5">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-white">{discussion.title}</h3>
            {discussion.body && <p className="text-xs text-slate-400 mt-1">{discussion.body}</p>}
            {discussion.file_path && (
              <span className="inline-flex items-center gap-1 mt-2 text-[11px] font-mono text-slate-500">
                <FileCode size={12} /> {discussion.file_path}
              </span>
            )}
          </div>
          <button
            onClick={toggleResolve}
            className={`shrink-0 flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border ${
              discussion.status === 'open'
                ? 'border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/10'
                : 'border-white/10 text-slate-400 hover:bg-white/5'
            }`}
          >
            {discussion.status === 'open' ? <><CheckCircle2 size={13} /> Resolve</> : <><RotateCcw size={13} /> Reopen</>}
          </button>
        </div>
      </Card>

      <div className="space-y-3">
        {discussion.replies.map((r) => (
          <Card key={r.id} className="p-4">
            {editingId === r.id ? (
              <div className="space-y-2">
                <textarea
                  value={editValue}
                  onChange={(e) => setEditValue(e.target.value)}
                  aria-label="Edit reply"
                  className="w-full bg-white/5 border border-cyan-500/30 rounded-lg px-3 py-2 text-xs text-slate-200 outline-none"
                  rows={2}
                />
                <div className="flex gap-2">
                  <button onClick={() => handleEditSubmit(r.id)} className="text-xs text-cyan-300 font-medium">Save</button>
                  <button onClick={() => setEditingId(null)} className="text-xs text-slate-500">Cancel</button>
                </div>
              </div>
            ) : (
              <>
                <div className="flex items-start justify-between gap-2">
                  <p className="text-xs text-slate-300 flex-1">{r.body}</p>
                  {r.author_id === user?.id && !r.is_deleted && (
                    <div className="flex gap-1 shrink-0">
                      <button
                        onClick={() => { setEditingId(r.id); setEditValue(r.body) }}
                        aria-label="Edit reply"
                        className="p-1 rounded text-slate-500 hover:text-slate-200"
                      >
                        <Pencil size={12} />
                      </button>
                      <button
                        onClick={() => handleDelete(r.id)}
                        aria-label="Delete reply"
                        className="p-1 rounded text-slate-500 hover:text-red-400"
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  )}
                </div>
                <p className="text-[10px] text-slate-600 mt-1.5">
                  {r.author_username} · {formatDateTime(r.created_at)}
                  {r.edited_at && ' (edited)'}
                </p>
              </>
            )}
          </Card>
        ))}
      </div>

      <Card className="p-4">
        <form onSubmit={handleReply} className="flex gap-2">
          <input
            value={replyBody}
            onChange={(e) => setReplyBody(e.target.value)}
            placeholder="Write a reply..."
            aria-label="Reply"
            className="flex-1 bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
          />
          <button
            type="submit"
            disabled={sending || !replyBody.trim()}
            className="px-3 py-2 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25 disabled:opacity-40"
          >
            {sending ? <Loader2 size={12} className="animate-spin" /> : 'Reply'}
          </button>
        </form>
      </Card>
    </div>
  )
}

export default function DiscussionsTab({ workspaceId }) {
  const [discussions, setDiscussions] = useState(null)
  const [error, setError] = useState(null)
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [filePath, setFilePath] = useState('')
  const [creating, setCreating] = useState(false)
  const [openId, setOpenId] = useState(null)
  const toast = useToast()

  const load = useCallback(async () => {
    setError(null)
    try {
      setDiscussions(await workspaceService.listDiscussions(workspaceId))
    } catch (err) {
      setError(err.message || 'Failed to load discussions')
    }
  }, [workspaceId])

  useEffect(() => { load() }, [load])

  const handleCreate = async (e) => {
    e.preventDefault()
    if (!title.trim()) return
    setCreating(true)
    try {
      await workspaceService.createDiscussion(workspaceId, {
        title: title.trim(), body: body.trim(), file_path: filePath.trim() || undefined,
      })
      setTitle(''); setBody(''); setFilePath('')
      await load()
    } catch (err) {
      toast.error(err.message || 'Failed to create discussion')
    } finally {
      setCreating(false)
    }
  }

  if (openId) {
    return (
      <DiscussionThread
        workspaceId={workspaceId}
        discussionId={openId}
        onBack={() => setOpenId(null)}
        onChanged={load}
      />
    )
  }

  if (error) return <ErrorState message={error} onRetry={load} />
  if (discussions === null) return <LoadingState label="Loading discussions..." />

  return (
    <div className="space-y-4">
      <Card className="p-4">
        <form onSubmit={handleCreate} className="space-y-2">
          <div className="flex gap-2">
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Discussion title"
              aria-label="Discussion title"
              className="flex-1 bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
            />
            <input
              value={filePath}
              onChange={(e) => setFilePath(e.target.value)}
              placeholder="File path (optional)"
              aria-label="File path"
              className="w-56 bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
            />
          </div>
          <textarea
            value={body}
            onChange={(e) => setBody(e.target.value)}
            placeholder="Details (optional)"
            aria-label="Discussion body"
            rows={2}
            className="w-full bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
          />
          <button
            type="submit"
            disabled={creating || !title.trim()}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25 disabled:opacity-40"
          >
            {creating ? <Loader2 size={12} className="animate-spin" /> : <Plus size={12} />} New discussion
          </button>
        </form>
      </Card>

      {discussions.length === 0 ? (
        <EmptyState icon={MessageSquare} title="No discussions yet" description="Start one above." />
      ) : (
        <div className="space-y-2">
          {discussions.map((d) => (
            <Card key={d.id} className="p-4 cursor-pointer hover:border-cyan-500/30" onClick={() => setOpenId(d.id)}>
              <div className="flex items-center justify-between gap-2">
                <div>
                  <p className="text-sm text-slate-200 font-medium">{d.title}</p>
                  <p className="text-[11px] text-slate-500 mt-0.5">
                    {d.created_by_username} · {formatDateTime(d.updated_at)} · {d.reply_count} repl{d.reply_count === 1 ? 'y' : 'ies'}
                  </p>
                </div>
                <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase border ${
                  d.status === 'open'
                    ? 'text-emerald-300 bg-emerald-500/10 border-emerald-500/20'
                    : 'text-slate-400 bg-slate-500/10 border-slate-500/20'
                }`}>
                  {d.status}
                </span>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  )
}
