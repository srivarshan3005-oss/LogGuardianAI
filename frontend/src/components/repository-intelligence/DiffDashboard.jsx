import { useState, useCallback, useEffect } from 'react'
import {
  GitCompare, GitBranch, GitCommit, Loader2, AlertTriangle, FileCode2, Columns, Rows, Sparkles,
  Plus, Minus, Pencil, ArrowRight,
} from 'lucide-react'
import LoadingState from '../LoadingState'
import EmptyState from '../EmptyState'
import * as repositoryService from '../../services/repositoryService'
import { useToast } from '../../hooks/useToast'

const STATUS_STYLES = {
  added: 'text-emerald-400 border-emerald-500/30 bg-emerald-500/10',
  removed: 'text-red-400 border-red-500/30 bg-red-500/10',
  modified: 'text-amber-400 border-amber-500/30 bg-amber-500/10',
  changed: 'text-amber-400 border-amber-500/30 bg-amber-500/10',
  renamed: 'text-cyan-400 border-cyan-500/30 bg-cyan-500/10',
}

const RISK_STYLES = {
  high: 'text-red-400 border-red-500/30 bg-red-500/10',
  medium: 'text-amber-400 border-amber-500/30 bg-amber-500/10',
  low: 'text-cyan-400 border-cyan-500/30 bg-cyan-500/10',
  none: 'text-slate-400 border-white/10 bg-white/5',
}

const SYMBOL_CHANGE_ICON = { added: Plus, removed: Minus, modified: Pencil }
const SYMBOL_CHANGE_COLOR = { added: 'text-emerald-400', removed: 'text-red-400', modified: 'text-amber-400' }

/** Reusable small metric tile — same pattern as HealthDashboard's MetricTile. */
function MetricTile({ label, value, accent = 'text-cyan-400' }) {
  return (
    <div className="p-2.5 rounded-lg border border-white/10 bg-white/[0.02]">
      <p className="text-[10px] text-slate-500 uppercase tracking-wide truncate mb-0.5">{label}</p>
      <p className={`text-base font-semibold ${accent}`}>{value}</p>
    </div>
  )
}

function PatchView({ patch }) {
  if (!patch) return <p className="text-[11px] text-slate-600 italic">No unified diff available for this file.</p>
  const lines = patch.split('\n')
  return (
    <div className="rounded-lg border border-white/10 bg-black/30 overflow-auto max-h-96 font-mono text-[11px] py-1">
      {lines.map((line, i) => {
        let cls = 'text-slate-500'
        if (line.startsWith('+') && !line.startsWith('+++')) cls = 'text-emerald-400 bg-emerald-500/[0.06]'
        else if (line.startsWith('-') && !line.startsWith('---')) cls = 'text-red-400 bg-red-500/[0.06]'
        else if (line.startsWith('@@')) cls = 'text-cyan-400'
        return <div key={i} className={`px-2 whitespace-pre ${cls}`}>{line || ' '}</div>
      })}
    </div>
  )
}

function SideBySideView({ baseContent, headContent }) {
  if (baseContent == null && headContent == null) {
    return <p className="text-[11px] text-slate-600 italic">No content available for a side-by-side comparison.</p>
  }
  const baseLines = (baseContent ?? '').split('\n')
  const headLines = (headContent ?? '').split('\n')
  const maxLines = Math.max(baseLines.length, headLines.length)
  return (
    <div className="grid grid-cols-2 gap-px max-h-96 overflow-auto rounded-lg border border-white/10 bg-black/30">
      <div className="font-mono text-[11px] bg-black/20 py-1">
        {Array.from({ length: maxLines }).map((_, i) => (
          <div key={i} className={`px-2 whitespace-pre ${baseLines[i] === undefined ? 'opacity-20' : ''} ${baseLines[i] !== headLines[i] ? 'bg-red-500/[0.06]' : ''}`}>
            {baseLines[i] ?? ''}
          </div>
        ))}
      </div>
      <div className="font-mono text-[11px] bg-black/20 py-1">
        {Array.from({ length: maxLines }).map((_, i) => (
          <div key={i} className={`px-2 whitespace-pre ${headLines[i] === undefined ? 'opacity-20' : ''} ${baseLines[i] !== headLines[i] ? 'bg-emerald-500/[0.06]' : ''}`}>
            {headLines[i] ?? ''}
          </div>
        ))}
      </div>
    </div>
  )
}

function FileDetail({ fileDiff, viewMode, setViewMode }) {
  return (
    <div className="p-3 rounded-lg border border-white/10 bg-white/[0.02] space-y-3">
      <div className="flex items-center justify-between">
        <p className="text-xs font-mono text-slate-300 truncate">
          {fileDiff.previous_path && <span className="text-slate-600">{fileDiff.previous_path} → </span>}
          {fileDiff.path}
        </p>
        <div className="flex items-center gap-1 shrink-0 ml-2">
          <button
            onClick={() => setViewMode('patch')}
            className={`px-2 py-1 rounded-md text-[10px] font-medium flex items-center gap-1 ${viewMode === 'patch' ? 'bg-cyan-500/20 text-cyan-300' : 'text-slate-500 hover:bg-white/5'}`}
          >
            <Rows size={11} /> Unified
          </button>
          <button
            onClick={() => setViewMode('side-by-side')}
            className={`px-2 py-1 rounded-md text-[10px] font-medium flex items-center gap-1 ${viewMode === 'side-by-side' ? 'bg-cyan-500/20 text-cyan-300' : 'text-slate-500 hover:bg-white/5'}`}
          >
            <Columns size={11} /> Side-by-side
          </button>
        </div>
      </div>

      {viewMode === 'patch'
        ? <PatchView patch={fileDiff.patch} />
        : <SideBySideView baseContent={fileDiff.base_content} headContent={fileDiff.head_content} />}

      {/* Symbol diff viewer */}
      <div>
        <p className="text-[10px] font-semibold text-slate-500 uppercase tracking-wide mb-1">Symbol changes</p>
        {fileDiff.symbol_diff.length === 0 ? (
          <p className="text-[11px] text-slate-600 italic">No symbol-level changes detected.</p>
        ) : (
          <div className="space-y-1">
            {fileDiff.symbol_diff.map((s) => {
              const Icon = SYMBOL_CHANGE_ICON[s.change] || Pencil
              return (
                <div key={`${s.name}-${s.kind}`} className="flex items-center gap-1.5 p-1.5 rounded-lg border border-white/10 bg-white/[0.02] text-[11px]">
                  <Icon size={11} className={`shrink-0 ${SYMBOL_CHANGE_COLOR[s.change]}`} />
                  <span className="font-mono text-slate-300 truncate">{s.name} <span className="text-slate-600">({s.kind})</span></span>
                  {s.change === 'modified' && (
                    <span className="text-slate-600 truncate ml-auto font-mono text-[10px]">
                      {s.before_signature} <ArrowRight size={9} className="inline mx-0.5" /> {s.after_signature}
                    </span>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </div>

      {/* Dependency diff visualization */}
      <div className="grid grid-cols-2 gap-3">
        <div>
          <p className="text-[10px] font-semibold text-slate-500 uppercase tracking-wide mb-1">Imports added</p>
          {fileDiff.dependency_diff.added.length === 0 ? (
            <p className="text-[11px] text-slate-600 italic">None</p>
          ) : (
            <div className="flex flex-wrap gap-1">
              {fileDiff.dependency_diff.added.map((d) => (
                <span key={d} className="px-1.5 py-0.5 rounded-md bg-emerald-500/10 border border-emerald-500/20 text-[10px] font-mono text-emerald-300">{d}</span>
              ))}
            </div>
          )}
        </div>
        <div>
          <p className="text-[10px] font-semibold text-slate-500 uppercase tracking-wide mb-1">Imports removed</p>
          {fileDiff.dependency_diff.removed.length === 0 ? (
            <p className="text-[11px] text-slate-600 italic">None</p>
          ) : (
            <div className="flex flex-wrap gap-1">
              {fileDiff.dependency_diff.removed.map((d) => (
                <span key={d} className="px-1.5 py-0.5 rounded-md bg-red-500/10 border border-red-500/20 text-[10px] font-mono text-red-300">{d}</span>
              ))}
            </div>
          )}
        </div>
      </div>

      {fileDiff.semantic_similarity !== null && (
        <p className="text-[10px] text-slate-500">
          Semantic similarity: <span className="text-slate-300">{Math.round(fileDiff.semantic_similarity * 100)}%</span>
          {fileDiff.significant_semantic_change && <span className="text-amber-400 ml-1.5">— substantial content change</span>}
        </p>
      )}
    </div>
  )
}

export default function DiffDashboard({ repoId, repo, onOpenFile }) {
  const toast = useToast()
  const [branches, setBranches] = useState([])
  const [branchesLoading, setBranchesLoading] = useState(false)
  const [base, setBase] = useState('')
  const [head, setHead] = useState('')
  const [baseCommits, setBaseCommits] = useState([])
  const [headCommits, setHeadCommits] = useState([])

  const [diff, setDiff] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [selectedPath, setSelectedPath] = useState(null)
  const [viewMode, setViewMode] = useState('patch')

  useEffect(() => {
    let cancelled = false
    setBranchesLoading(true)
    repositoryService.getDiffBranches(repoId)
      .then((data) => {
        if (cancelled) return
        setBranches(data)
        const defaultBranch = repo?.default_branch
        const fallback = data[0]?.name || ''
        if (!base) setBase(defaultBranch && data.some((b) => b.name === defaultBranch) ? defaultBranch : fallback)
        if (!head) setHead(fallback)
      })
      .catch(() => {})
      .finally(() => { if (!cancelled) setBranchesLoading(false) })
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [repoId])

  const loadCommitsFor = useCallback(async (branch, setter) => {
    if (!branch) return
    try {
      setter(await repositoryService.getDiffCommits(repoId, branch))
    } catch {
      setter([])
    }
  }, [repoId])

  useEffect(() => { if (branches.some((b) => b.name === base)) loadCommitsFor(base, setBaseCommits) }, [base, branches, loadCommitsFor])
  useEffect(() => { if (branches.some((b) => b.name === head)) loadCommitsFor(head, setHeadCommits) }, [head, branches, loadCommitsFor])

  const runDiff = useCallback(async () => {
    if (!base.trim() || !head.trim()) return
    setLoading(true)
    setError('')
    setSelectedPath(null)
    try {
      setDiff(await repositoryService.getRepositoryDiff(repoId, base.trim(), head.trim()))
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Failed to compute diff')
      toast.error(err.response?.data?.detail || err.message || 'Failed to compute diff')
    } finally {
      setLoading(false)
    }
  }, [base, head, repoId, toast])

  const selectedFileDiff = diff?.file_diffs.find((fd) => fd.path === selectedPath) || null

  return (
    <div className="space-y-4">
      {/* Base/head selectors */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div className="p-2.5 rounded-lg border border-white/10 bg-white/[0.02]">
          <p className="text-[10px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
            <GitBranch size={11} /> Base
          </p>
          <select
            value={branches.some((b) => b.name === base) ? base : ''}
            onChange={(e) => setBase(e.target.value)}
            disabled={branchesLoading}
            className="w-full mb-1.5 px-2 py-1 rounded-md bg-white/5 border border-white/10 text-xs text-slate-300"
          >
            <option value="" disabled>{branchesLoading ? 'Loading branches...' : 'Select a branch'}</option>
            {branches.map((b) => <option key={b.name} value={b.name}>{b.name}</option>)}
          </select>
          <input
            value={base} onChange={(e) => setBase(e.target.value)}
            placeholder="branch, tag, or commit SHA"
            className="w-full px-2 py-1 rounded-md bg-white/5 border border-white/10 text-xs font-mono text-slate-300 mb-1.5"
          />
          {baseCommits.length > 0 && (
            <select
              onChange={(e) => e.target.value && setBase(e.target.value)}
              className="w-full px-2 py-1 rounded-md bg-white/5 border border-white/10 text-[10px] text-slate-400"
              defaultValue=""
            >
              <option value="" disabled>Or pick a recent commit...</option>
              {baseCommits.map((c) => (
                <option key={c.sha} value={c.sha}>{c.sha.slice(0, 7)} — {c.message}</option>
              ))}
            </select>
          )}
        </div>

        <div className="p-2.5 rounded-lg border border-white/10 bg-white/[0.02]">
          <p className="text-[10px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
            <GitCommit size={11} /> Head
          </p>
          <select
            value={branches.some((b) => b.name === head) ? head : ''}
            onChange={(e) => setHead(e.target.value)}
            disabled={branchesLoading}
            className="w-full mb-1.5 px-2 py-1 rounded-md bg-white/5 border border-white/10 text-xs text-slate-300"
          >
            <option value="" disabled>{branchesLoading ? 'Loading branches...' : 'Select a branch'}</option>
            {branches.map((b) => <option key={b.name} value={b.name}>{b.name}</option>)}
          </select>
          <input
            value={head} onChange={(e) => setHead(e.target.value)}
            placeholder="branch, tag, or commit SHA"
            className="w-full px-2 py-1 rounded-md bg-white/5 border border-white/10 text-xs font-mono text-slate-300 mb-1.5"
          />
          {headCommits.length > 0 && (
            <select
              onChange={(e) => e.target.value && setHead(e.target.value)}
              className="w-full px-2 py-1 rounded-md bg-white/5 border border-white/10 text-[10px] text-slate-400"
              defaultValue=""
            >
              <option value="" disabled>Or pick a recent commit...</option>
              {headCommits.map((c) => (
                <option key={c.sha} value={c.sha}>{c.sha.slice(0, 7)} — {c.message}</option>
              ))}
            </select>
          )}
        </div>
      </div>

      <button
        onClick={runDiff}
        disabled={!base.trim() || !head.trim() || loading}
        className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25 disabled:opacity-40"
      >
        {loading ? <Loader2 size={12} className="animate-spin" /> : <GitCompare size={12} />}
        Compare
      </button>

      {error && (
        <div className="flex items-center gap-1.5 p-2 rounded-lg border border-red-500/20 bg-red-500/[0.04] text-[11px] text-red-300">
          <AlertTriangle size={11} className="shrink-0" /> {error}
        </div>
      )}

      {loading && <LoadingState label="Computing diff..." />}

      {!loading && diff && diff.metrics.files_changed === 0 && (
        <EmptyState title="No differences" description={`${diff.base} and ${diff.head} are identical.`} />
      )}

      {!loading && diff && diff.metrics.files_changed > 0 && (
        <div className="space-y-4">
          {/* AI summary panel */}
          <div className={`p-3 rounded-lg border ${RISK_STYLES[diff.ai_summary.risk_level] || RISK_STYLES.none}`}>
            <p className="text-[10px] font-semibold uppercase tracking-wide mb-1 flex items-center gap-1.5 opacity-80">
              <Sparkles size={11} /> Change summary — {diff.ai_summary.risk_level} risk
            </p>
            <p className="text-xs">{diff.ai_summary.summary}</p>
            {diff.ai_summary.highlights.length > 0 && (
              <ul className="mt-1.5 space-y-0.5">
                {diff.ai_summary.highlights.map((h, i) => (
                  <li key={i} className="text-[11px] opacity-90">• {h}</li>
                ))}
              </ul>
            )}
          </div>

          {/* Metrics */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
            <MetricTile label="Files changed" value={diff.metrics.files_changed} />
            <MetricTile label="Additions" value={`+${diff.metrics.total_additions}`} accent="text-emerald-400" />
            <MetricTile label="Deletions" value={`-${diff.metrics.total_deletions}`} accent="text-red-400" />
            <MetricTile label="Net change" value={diff.metrics.net_line_change} />
          </div>

          {/* File diff viewer — file list */}
          <div>
            <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Changed files</p>
            <div className="space-y-1 max-h-56 overflow-auto">
              {diff.files.map((f) => (
                <button
                  key={f.path}
                  onClick={() => { setSelectedPath(f.path); setViewMode('patch') }}
                  className={`w-full flex items-center justify-between text-left p-1.5 rounded-lg border text-[11px] ${selectedPath === f.path ? 'border-cyan-500/40 bg-cyan-500/[0.06]' : 'border-white/10 bg-white/[0.02] hover:border-cyan-500/30'}`}
                >
                  <span className="flex items-center gap-1.5 min-w-0">
                    <FileCode2 size={11} className="text-slate-500 shrink-0" />
                    <span className="font-mono text-slate-300 truncate">{f.path}</span>
                  </span>
                  <span className="flex items-center gap-1.5 shrink-0 ml-2">
                    <span className={`px-1.5 py-0.5 rounded-md border text-[9px] font-semibold uppercase ${STATUS_STYLES[f.status] || STATUS_STYLES.modified}`}>{f.status}</span>
                    <span className="text-emerald-400">+{f.additions}</span>
                    <span className="text-red-400">-{f.deletions}</span>
                  </span>
                </button>
              ))}
            </div>
            {diff.truncated && (
              <p className="text-[10px] text-slate-600 italic mt-1">
                Some files weren't deep-diffed (symbol/dependency/semantic) — increase deep_limit for a fuller diff.
              </p>
            )}
          </div>

          {/* API impact */}
          {diff.api_impact.length > 0 && (
            <div>
              <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
                <AlertTriangle size={11} /> API impact
              </p>
              <div className="space-y-1">
                {diff.api_impact.map((i) => (
                  <button
                    key={`${i.path}-${i.name}`}
                    onClick={() => onOpenFile && onOpenFile(repoId, i.path, null, '')}
                    className="w-full flex items-center justify-between text-left p-1.5 rounded-lg border border-red-500/20 bg-red-500/[0.04] text-[11px]"
                  >
                    <span className="font-mono text-slate-300 truncate">{i.name} <span className="text-slate-600">({i.kind})</span></span>
                    <span className="text-red-300 shrink-0 ml-2">{i.change}</span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Selected file detail: patch / side-by-side / symbol / dependency */}
          {selectedFileDiff && (
            <FileDetail fileDiff={selectedFileDiff} viewMode={viewMode} setViewMode={setViewMode} />
          )}
          {selectedPath && !selectedFileDiff && (
            <p className="text-[11px] text-slate-600 italic">
              This file wasn't within the deep-diff limit, so no symbol/dependency/semantic detail is available for it.
            </p>
          )}
        </div>
      )}

      {!loading && !diff && !error && (
        <p className="text-xs text-slate-500 italic">Pick a base and head ref (branch, tag, or commit) and click Compare.</p>
      )}
    </div>
  )
}
