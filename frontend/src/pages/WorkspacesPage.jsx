import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { Users, Plus, Trash2, Pencil, ArrowRight, Loader2, GitBranch } from 'lucide-react'
import Card from '../components/Card'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import EmptyState from '../components/EmptyState'
import * as workspaceService from '../services/workspaceService'
import * as repositoryService from '../services/repositoryService'
import { formatDateTime } from '../utils/formatters'
import { useToast } from '../hooks/useToast'

const ROLE_STYLE = {
  owner: 'text-amber-300 bg-amber-500/10 border-amber-500/20',
  admin: 'text-cyan-300 bg-cyan-500/10 border-cyan-500/20',
  member: 'text-emerald-300 bg-emerald-500/10 border-emerald-500/20',
  viewer: 'text-slate-400 bg-slate-500/10 border-slate-500/20',
}

export function RoleBadge({ role }) {
  return (
    <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase border ${ROLE_STYLE[role] || ROLE_STYLE.viewer}`}>
      {role}
    </span>
  )
}

export default function WorkspacesPage() {
  const [workspaces, setWorkspaces] = useState([])
  const [repos, setRepos] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [repositoryId, setRepositoryId] = useState('')
  const [renamingId, setRenamingId] = useState(null)
  const [renameValue, setRenameValue] = useState('')
  const navigate = useNavigate()
  const toast = useToast()

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [ws, repoList] = await Promise.all([
        workspaceService.listWorkspaces(),
        repositoryService.listRepositories().catch(() => []),
      ])
      setWorkspaces(ws)
      setRepos(repoList)
    } catch (err) {
      setError(err.message || 'Failed to load workspaces')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const handleCreate = async (e) => {
    e.preventDefault()
    if (!name.trim()) return
    setCreating(true)
    try {
      const ws = await workspaceService.createWorkspace({
        name: name.trim(), description: description.trim(), repository_id: repositoryId || undefined,
      })
      setWorkspaces((prev) => [ws, ...prev])
      setName(''); setDescription(''); setRepositoryId('')
      toast.success('Workspace created')
    } catch (err) {
      toast.error(err.message || 'Failed to create workspace')
    } finally {
      setCreating(false)
    }
  }

  const startRename = (ws) => {
    setRenamingId(ws.id)
    setRenameValue(ws.name)
  }

  const submitRename = async (ws) => {
    if (!renameValue.trim() || renameValue === ws.name) {
      setRenamingId(null)
      return
    }
    try {
      const updated = await workspaceService.updateWorkspace(ws.id, { name: renameValue.trim() })
      setWorkspaces((prev) => prev.map((w) => (w.id === ws.id ? updated : w)))
    } catch (err) {
      toast.error(err.message || 'Failed to rename workspace')
    } finally {
      setRenamingId(null)
    }
  }

  const handleDelete = async (ws) => {
    if (!window.confirm(`Delete workspace "${ws.name}"? This cannot be undone.`)) return
    try {
      await workspaceService.deleteWorkspace(ws.id)
      setWorkspaces((prev) => prev.filter((w) => w.id !== ws.id))
    } catch (err) {
      toast.error(err.message || 'Failed to delete workspace')
    }
  }

  if (loading) return <LoadingState label="Loading workspaces..." />
  if (error) return <ErrorState message={error} onRetry={load} />

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-white flex items-center gap-2">
          <Users size={20} className="text-cyan-400" /> Collaboration Workspaces
        </h1>
        <p className="text-sm text-slate-400 mt-1">
          Share repository analysis, discussions, and code review with your team.
        </p>
      </div>

      <Card className="p-5">
        <h2 className="text-sm font-semibold text-slate-200 mb-3">Create workspace</h2>
        <form onSubmit={handleCreate} className="grid sm:grid-cols-4 gap-3">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Workspace name"
            aria-label="Workspace name"
            className="sm:col-span-1 bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200 outline-none focus:border-cyan-500/50"
          />
          <input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Description (optional)"
            aria-label="Description"
            className="sm:col-span-2 bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200 outline-none focus:border-cyan-500/50"
          />
          <select
            value={repositoryId}
            onChange={(e) => setRepositoryId(e.target.value)}
            aria-label="Repository"
            className="bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200 outline-none focus:border-cyan-500/50"
          >
            <option value="">No repository</option>
            {repos.map((r) => (
              <option key={r.id} value={r.id}>{r.owner}/{r.name}</option>
            ))}
          </select>
          <button
            type="submit"
            disabled={creating || !name.trim()}
            className="sm:col-span-4 justify-self-start flex items-center gap-2 px-4 py-2 rounded-xl bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-sm font-medium hover:bg-cyan-500/25 disabled:opacity-40"
          >
            {creating ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />}
            Create workspace
          </button>
        </form>
      </Card>

      {workspaces.length === 0 ? (
        <EmptyState icon={Users} title="No workspaces yet" description="Create one above to start collaborating." />
      ) : (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {workspaces.map((ws) => (
            <Card key={ws.id} className="p-5 flex flex-col gap-3">
              <div className="flex items-start justify-between gap-2">
                {renamingId === ws.id ? (
                  <input
                    autoFocus
                    value={renameValue}
                    onChange={(e) => setRenameValue(e.target.value)}
                    onBlur={() => submitRename(ws)}
                    onKeyDown={(e) => { if (e.key === 'Enter') submitRename(ws) }}
                    aria-label={`Rename ${ws.name}`}
                    className="bg-white/5 border border-cyan-500/30 rounded-lg px-2 py-1 text-sm text-white outline-none flex-1"
                  />
                ) : (
                  <h3 className="text-sm font-semibold text-white">{ws.name}</h3>
                )}
                <RoleBadge role={ws.my_role} />
              </div>
              {ws.description && <p className="text-xs text-slate-400 line-clamp-2">{ws.description}</p>}
              <div className="flex items-center gap-3 text-[11px] text-slate-500">
                <span className="flex items-center gap-1"><Users size={12} /> {ws.member_count} member{ws.member_count === 1 ? '' : 's'}</span>
                {ws.repository_id && <span className="flex items-center gap-1"><GitBranch size={12} /> linked repo</span>}
              </div>
              <p className="text-[11px] text-slate-600">Updated {formatDateTime(ws.updated_at)}</p>
              <div className="flex items-center justify-between mt-auto pt-2 border-t border-white/5">
                <button
                  onClick={() => navigate(`/workspaces/${ws.id}`)}
                  className="flex items-center gap-1.5 text-xs font-medium text-cyan-300 hover:text-cyan-200"
                >
                  Open <ArrowRight size={13} />
                </button>
                {(ws.my_role === 'owner' || ws.my_role === 'admin') && (
                  <div className="flex items-center gap-1">
                    <button
                      onClick={() => startRename(ws)}
                      aria-label={`Rename workspace ${ws.name}`}
                      className="p-1.5 rounded-lg text-slate-500 hover:text-slate-200 hover:bg-white/5"
                    >
                      <Pencil size={13} />
                    </button>
                    {ws.my_role === 'owner' && (
                      <button
                        onClick={() => handleDelete(ws)}
                        aria-label={`Delete workspace ${ws.name}`}
                        className="p-1.5 rounded-lg text-slate-500 hover:text-red-400 hover:bg-red-500/10"
                      >
                        <Trash2 size={13} />
                      </button>
                    )}
                  </div>
                )}
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  )
}
