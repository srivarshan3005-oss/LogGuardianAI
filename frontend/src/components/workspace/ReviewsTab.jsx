import { useState, useEffect, useCallback } from 'react'
import { GitPullRequest, Plus, Loader2, ArrowLeft, CheckCircle2, MessageSquarePlus } from 'lucide-react'
import Card from '../Card'
import LoadingState from '../LoadingState'
import ErrorState from '../ErrorState'
import EmptyState from '../EmptyState'
import * as workspaceService from '../../services/workspaceService'
import { formatDateTime } from '../../utils/formatters'
import { useToast } from '../../hooks/useToast'

const STATUS_STYLE = {
  open: 'text-cyan-300 bg-cyan-500/10 border-cyan-500/20',
  changes_requested: 'text-amber-300 bg-amber-500/10 border-amber-500/20',
  approved: 'text-emerald-300 bg-emerald-500/10 border-emerald-500/20',
  merged: 'text-violet-300 bg-violet-500/10 border-violet-500/20',
  closed: 'text-slate-400 bg-slate-500/10 border-slate-500/20',
}

const STATUSES = ['open', 'changes_requested', 'approved', 'merged', 'closed']

function ReviewDetail({ workspaceId, reviewId, onBack, onChanged }) {
  const [review, setReview] = useState(null)
  const [diff, setDiff] = useState(null)
  const [diffError, setDiffError] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [commentBody, setCommentBody] = useState('')
  const [commentFile, setCommentFile] = useState('')
  const [sending, setSending] = useState(false)
  const toast = useToast()

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [r] = await Promise.all([
        workspaceService.getReview(workspaceId, reviewId),
      ])
      setReview(r)
      try {
        setDiff(await workspaceService.getReviewDiff(workspaceId, reviewId))
        setDiffError(null)
      } catch (err) {
        setDiffError(err.message || 'Failed to load diff')
      }
    } catch (err) {
      setError(err.message || 'Failed to load review')
    } finally {
      setLoading(false)
    }
  }, [workspaceId, reviewId])

  useEffect(() => { load() }, [load])

  const handleComment = async (e) => {
    e.preventDefault()
    if (!commentBody.trim()) return
    setSending(true)
    try {
      await workspaceService.addReviewComment(workspaceId, reviewId, {
        body: commentBody.trim(), file_path: commentFile.trim() || undefined,
      })
      setCommentBody(''); setCommentFile('')
      await load()
    } catch (err) {
      toast.error(err.message || 'Failed to add comment')
    } finally {
      setSending(false)
    }
  }

  const resolveComment = async (commentId) => {
    try {
      await workspaceService.resolveReviewComment(workspaceId, reviewId, commentId)
      await load()
    } catch (err) {
      toast.error(err.message || 'Failed to resolve comment')
    }
  }

  const setStatus = async (status) => {
    try {
      await workspaceService.updateReview(workspaceId, reviewId, { status })
      await load()
      onChanged?.()
    } catch (err) {
      toast.error(err.message || 'Failed to update review status')
    }
  }

  if (loading) return <LoadingState label="Loading review..." />
  if (error) return <ErrorState message={error} onRetry={load} />
  if (!review) return null

  return (
    <div className="space-y-4">
      <button onClick={onBack} className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-200">
        <ArrowLeft size={13} /> Back to reviews
      </button>

      <Card className="p-5">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-white">{review.title}</h3>
            {review.description && <p className="text-xs text-slate-400 mt-1">{review.description}</p>}
            <p className="text-[11px] text-slate-500 mt-2 font-mono">{review.base_ref} → {review.head_ref}</p>
          </div>
          <select
            value={review.status}
            onChange={(e) => setStatus(e.target.value)}
            aria-label="Review status"
            className={`shrink-0 px-2.5 py-1 rounded-lg text-[11px] font-semibold uppercase border outline-none ${STATUS_STYLE[review.status]}`}
          >
            {STATUSES.map((s) => <option key={s} value={s}>{s.replaceAll('_', ' ')}</option>)}
          </select>
        </div>
      </Card>

      <Card className="p-5">
        <h4 className="text-xs font-semibold text-slate-300 mb-2">Diff</h4>
        {diffError ? (
          <p className="text-xs text-red-400">{diffError}</p>
        ) : !diff ? (
          <LoadingState label="Loading diff..." />
        ) : (
          <div className="space-y-1.5">
            <p className="text-[11px] text-slate-500">
              {diff.ahead_by ?? 0} commit{diff.ahead_by === 1 ? '' : 's'} ahead, {diff.files?.length ?? 0} file{diff.files?.length === 1 ? '' : 's'} changed
            </p>
            {(diff.files || []).map((f) => (
              <div key={f.path} className="text-xs font-mono text-slate-300 flex items-center justify-between border-b border-white/5 py-1.5 last:border-0">
                <span>{f.path}</span>
                <span className="text-[10px] text-slate-500 uppercase">{f.status}</span>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card className="p-5">
        <h4 className="text-xs font-semibold text-slate-300 mb-3">Comments</h4>
        <div className="space-y-2 mb-3">
          {review.comments.length === 0 && <p className="text-xs text-slate-500">No comments yet.</p>}
          {review.comments.map((c) => (
            <div key={c.id} className="text-xs border-b border-white/5 pb-2 last:border-0">
              <div className="flex items-start justify-between gap-2">
                <p className="text-slate-300">{c.body}</p>
                {!c.resolved && (
                  <button
                    onClick={() => resolveComment(c.id)}
                    aria-label="Resolve comment"
                    className="shrink-0 text-emerald-400 hover:text-emerald-300"
                  >
                    <CheckCircle2 size={13} />
                  </button>
                )}
              </div>
              <p className="text-[10px] text-slate-600 mt-1">
                {c.author_username} {c.file_path && `· ${c.file_path}`} {c.resolved && '· resolved'}
              </p>
            </div>
          ))}
        </div>
        <form onSubmit={handleComment} className="flex gap-2">
          <input
            value={commentFile}
            onChange={(e) => setCommentFile(e.target.value)}
            placeholder="File (optional)"
            aria-label="Comment file path"
            className="w-40 bg-white/5 border border-white/10 rounded-lg px-2 py-1.5 text-xs text-slate-200 outline-none"
          />
          <input
            value={commentBody}
            onChange={(e) => setCommentBody(e.target.value)}
            placeholder="Add a comment..."
            aria-label="Comment body"
            className="flex-1 bg-white/5 border border-white/10 rounded-lg px-3 py-1.5 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
          />
          <button
            type="submit"
            disabled={sending || !commentBody.trim()}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25 disabled:opacity-40"
          >
            {sending ? <Loader2 size={12} className="animate-spin" /> : <MessageSquarePlus size={12} />}
          </button>
        </form>
      </Card>
    </div>
  )
}

export default function ReviewsTab({ workspaceId, hasRepository }) {
  const [reviews, setReviews] = useState(null)
  const [error, setError] = useState(null)
  const [title, setTitle] = useState('')
  const [baseRef, setBaseRef] = useState('main')
  const [headRef, setHeadRef] = useState('')
  const [creating, setCreating] = useState(false)
  const [openId, setOpenId] = useState(null)
  const toast = useToast()

  const load = useCallback(async () => {
    if (!hasRepository) return
    setError(null)
    try {
      setReviews(await workspaceService.listReviews(workspaceId))
    } catch (err) {
      setError(err.message || 'Failed to load reviews')
    }
  }, [workspaceId, hasRepository])

  useEffect(() => { load() }, [load])

  const handleCreate = async (e) => {
    e.preventDefault()
    if (!title.trim() || !baseRef.trim() || !headRef.trim()) return
    setCreating(true)
    try {
      await workspaceService.createReview(workspaceId, {
        title: title.trim(), base_ref: baseRef.trim(), head_ref: headRef.trim(),
      })
      setTitle(''); setHeadRef('')
      await load()
    } catch (err) {
      toast.error(err.message || 'Failed to create review')
    } finally {
      setCreating(false)
    }
  }

  if (!hasRepository) {
    return <EmptyState icon={GitPullRequest} title="No repository linked" description="Link a repository to this workspace to open code reviews." />
  }

  if (openId) {
    return <ReviewDetail workspaceId={workspaceId} reviewId={openId} onBack={() => setOpenId(null)} onChanged={load} />
  }

  if (error) return <ErrorState message={error} onRetry={load} />
  if (reviews === null) return <LoadingState label="Loading reviews..." />

  return (
    <div className="space-y-4">
      <Card className="p-4">
        <form onSubmit={handleCreate} className="grid sm:grid-cols-4 gap-2">
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Review title"
            aria-label="Review title"
            className="sm:col-span-2 bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
          />
          <input
            value={baseRef}
            onChange={(e) => setBaseRef(e.target.value)}
            placeholder="Base ref"
            aria-label="Base ref"
            className="bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
          />
          <input
            value={headRef}
            onChange={(e) => setHeadRef(e.target.value)}
            placeholder="Head ref"
            aria-label="Head ref"
            className="bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
          />
          <button
            type="submit"
            disabled={creating || !title.trim() || !baseRef.trim() || !headRef.trim()}
            className="sm:col-span-4 justify-self-start flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25 disabled:opacity-40"
          >
            {creating ? <Loader2 size={12} className="animate-spin" /> : <Plus size={12} />} New review
          </button>
        </form>
      </Card>

      {reviews.length === 0 ? (
        <EmptyState icon={GitPullRequest} title="No reviews yet" description="Create one above — it uses the existing Repository Diff Engine." />
      ) : (
        <div className="space-y-2">
          {reviews.map((r) => (
            <Card key={r.id} className="p-4 cursor-pointer hover:border-cyan-500/30" onClick={() => setOpenId(r.id)}>
              <div className="flex items-center justify-between gap-2">
                <div>
                  <p className="text-sm text-slate-200 font-medium">{r.title}</p>
                  <p className="text-[11px] text-slate-500 mt-0.5 font-mono">{r.base_ref} → {r.head_ref}</p>
                  <p className="text-[11px] text-slate-600">{formatDateTime(r.updated_at)} · {r.comment_count} comment{r.comment_count === 1 ? '' : 's'}</p>
                </div>
                <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase border ${STATUS_STYLE[r.status]}`}>
                  {r.status.replaceAll('_', ' ')}
                </span>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  )
}
