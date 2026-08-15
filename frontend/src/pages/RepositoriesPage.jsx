import { useState, useEffect, useCallback, useRef } from 'react'
import { GitBranch, Plus, RefreshCw, Trash2, Loader2, FileCode, ExternalLink, AlertCircle, Search, Hash, BarChart3 } from 'lucide-react'
import Card from '../components/Card'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import EmptyState from '../components/EmptyState'
import Pagination from '../components/Pagination'
import IntelligencePanel from '../components/repository-intelligence/IntelligencePanel'
import * as repositoryService from '../services/repositoryService'
import { useToast } from '../hooks/useToast'

function highlightText(text, term) {
  if (!term) return text
  const idx = text.toLowerCase().indexOf(term.toLowerCase())
  if (idx === -1) return text
  return (
    <>
      {text.slice(0, idx)}
      <mark className="bg-cyan-500/30 text-cyan-200 rounded px-0.5">{text.slice(idx, idx + term.length)}</mark>
      {text.slice(idx + term.length)}
    </>
  )
}

function FileLineView({ content, highlightLine, highlightTerm }) {
  const targetRef = useRef(null)

  useEffect(() => {
    targetRef.current?.scrollIntoView({ block: 'center' })
  }, [content, highlightLine])

  const lines = content.split('\n')
  return (
    <pre className="mono text-xs bg-black/40 border border-white/10 rounded-xl p-4 overflow-auto max-h-96">
      {lines.map((line, i) => {
        const lineNum = i + 1
        const isTarget = lineNum === highlightLine
        return (
          <div
            key={i}
            ref={isTarget ? targetRef : null}
            className={`flex gap-3 ${isTarget ? 'bg-cyan-500/10 -mx-4 px-4' : ''}`}
          >
            <span className="text-slate-600 select-none w-10 text-right shrink-0">{lineNum}</span>
            <span className="text-slate-300 whitespace-pre">
              {isTarget ? highlightText(line, highlightTerm) : line}
            </span>
          </div>
        )
      })}
    </pre>
  )
}

const STATUS_STYLE = {
  never_synced: 'text-slate-500 bg-slate-500/10 border-slate-500/20',
  syncing: 'text-cyan-400 bg-cyan-500/10 border-cyan-500/20',
  ok: 'text-emerald-400 bg-emerald-500/10 border-emerald-500/20',
  error: 'text-red-400 bg-red-500/10 border-red-500/20',
}

export default function RepositoriesPage() {
  const [repos, setRepos] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [ownerInput, setOwnerInput] = useState('')
  const [nameInput, setNameInput] = useState('')
  const [connecting, setConnecting] = useState(false)
  const [syncingId, setSyncingId] = useState(null)
  const [selectedId, setSelectedId] = useState(null)
  const [files, setFiles] = useState([])
  const [filesLoading, setFilesLoading] = useState(false)
  const [selectedFile, setSelectedFile] = useState(null)
  const [fileContent, setFileContent] = useState('')
  const [searchQuery, setSearchQuery] = useState('')
  const [searchMode, setSearchMode] = useState('code') // 'code' | 'symbols'
  const [searchResults, setSearchResults] = useState(null)
  const [searching, setSearching] = useState(false)
  const [stats, setStats] = useState(null)
  const [highlightLine, setHighlightLine] = useState(null)
  const [highlightTerm, setHighlightTerm] = useState('')
  const [filesPage, setFilesPage] = useState(0)
  const [resultsPage, setResultsPage] = useState(0)
  const PAGE_SIZE = 40
  const toast = useToast()

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await repositoryService.listRepositories()
      setRepos(data)
    } catch (err) {
      setError(err.message || 'Failed to load repositories')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const loadFiles = useCallback(async (repoId) => {
    setFilesLoading(true)
    setSelectedFile(null)
    setFileContent('')
    try {
      const data = await repositoryService.listFiles(repoId)
      setFiles(data)
    } catch (err) {
      toast.error(err.message || 'Failed to load files')
    } finally {
      setFilesLoading(false)
    }
  }, [toast])

  async function handleConnect(e) {
    e.preventDefault()
    if (!ownerInput.trim() || !nameInput.trim()) return
    setConnecting(true)
    try {
      const repo = await repositoryService.connectRepository(ownerInput.trim(), nameInput.trim())
      toast.success(`Connected ${repo.owner}/${repo.name}`)
      setOwnerInput('')
      setNameInput('')
      await load()
    } catch (err) {
      toast.error(err.message || 'Failed to connect repository')
    } finally {
      setConnecting(false)
    }
  }

  async function handleSync(id) {
    setSyncingId(id)
    try {
      const updated = await repositoryService.syncRepository(id)
      setRepos((prev) => prev.map((r) => (r.id === id ? updated : r)))
      if (updated.last_sync_status === 'ok') {
        toast.success(`Indexed ${updated.file_count} files`)
        if (selectedId === id) loadFiles(id)
      } else {
        toast.error(updated.last_sync_error || 'Sync failed')
      }
    } catch (err) {
      toast.error(err.message || 'Sync failed')
    } finally {
      setSyncingId(null)
    }
  }

  async function handleDisconnect(id) {
    try {
      await repositoryService.disconnectRepository(id)
      setRepos((prev) => prev.filter((r) => r.id !== id))
      if (selectedId === id) { setSelectedId(null); setFiles([]) }
      toast.success('Repository disconnected')
    } catch (err) {
      toast.error(err.message || 'Failed to disconnect')
    }
  }

  function selectRepo(id) {
    setSelectedId(id)
    setSearchResults(null)
    setStats(null)
    setFilesPage(0)
    loadFiles(id)
  }

  async function handleSearch(e) {
    e.preventDefault()
    if (searchQuery.trim().length < 2) {
      toast.error('Enter at least 2 characters to search')
      return
    }
    setSearching(true)
    setSelectedFile(null)
    setResultsPage(0)
    try {
      const results = searchMode === 'code'
        ? await repositoryService.searchCode(searchQuery.trim(), selectedId)
        : await repositoryService.searchSymbols(searchQuery.trim(), selectedId)
      setSearchResults(results)
    } catch (err) {
      toast.error(err.message || 'Search failed')
    } finally {
      setSearching(false)
    }
  }

  async function loadStats(id) {
    try {
      const data = await repositoryService.getRepositoryStats(id)
      setStats(data)
    } catch (err) {
      toast.error(err.message || 'Failed to load repository stats')
    }
  }

  async function openFileAtLine(repoId, path, line, term) {
    setSelectedId(repoId)
    setSearchResults(null)
    setStats(null)
    setHighlightLine(line || null)
    setHighlightTerm(term || '')
    try {
      const data = await repositoryService.getFileContent(repoId, path)
      setSelectedFile({ path, language: data.language })
      setFileContent(data.content ?? '')
    } catch (err) {
      toast.error(err.message || 'Failed to load file content')
    }
  }

  async function selectFile(file) {
    setSelectedFile(file)
    setFileContent('')
    setHighlightLine(null)
    setHighlightTerm('')
    try {
      const data = await repositoryService.getFileContent(selectedId, file.path)
      setFileContent(data.content ?? '(binary or unindexed file — no content available)')
    } catch (err) {
      toast.error(err.message || 'Failed to load file content')
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-100 flex items-center gap-2">
          <GitBranch size={22} className="text-cyan-400" /> Code intelligence
        </h1>
        <p className="text-sm text-slate-500 mt-1">
          Connect a public GitHub repository to index its file tree (read-only — no write access, no OAuth required for public repos).
        </p>
      </div>

      <Card className="p-5">
        <form onSubmit={handleConnect} className="flex flex-wrap items-end gap-3">
          <div>
            <label className="text-xs text-slate-500 mb-1 block">Owner</label>
            <input
              value={ownerInput}
              onChange={(e) => setOwnerInput(e.target.value)}
              placeholder="octocat"
              className="bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200 w-40 outline-none focus:border-cyan-500/50"
            />
          </div>
          <div>
            <label className="text-xs text-slate-500 mb-1 block">Repository</label>
            <input
              value={nameInput}
              onChange={(e) => setNameInput(e.target.value)}
              placeholder="Hello-World"
              className="bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200 w-48 outline-none focus:border-cyan-500/50"
            />
          </div>
          <button
            type="submit"
            disabled={connecting || !ownerInput.trim() || !nameInput.trim()}
            className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-sm font-medium hover:bg-cyan-500/25 disabled:opacity-40 transition-colors"
          >
            {connecting ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />}
            Connect
          </button>
        </form>
      </Card>

      {repos.length > 0 && (
        <Card className="p-5">
          <form onSubmit={handleSearch} className="flex flex-wrap items-end gap-3">
            <div className="flex-1 min-w-[200px]">
              <label className="text-xs text-slate-500 mb-1 block">
                Search {selectedId ? 'this repository' : 'all connected repositories'}
              </label>
              <input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={searchMode === 'code' ? 'e.g. charge_card' : 'e.g. PaymentService'}
                className="bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200 w-full outline-none focus:border-cyan-500/50"
              />
            </div>
            <div className="flex rounded-lg border border-white/10 overflow-hidden">
              <button
                type="button"
                onClick={() => setSearchMode('code')}
                className={`px-3 py-2 text-xs font-medium ${searchMode === 'code' ? 'bg-cyan-500/20 text-cyan-300' : 'text-slate-500 hover:bg-white/5'}`}
              >
                Code
              </button>
              <button
                type="button"
                onClick={() => setSearchMode('symbols')}
                className={`px-3 py-2 text-xs font-medium ${searchMode === 'symbols' ? 'bg-cyan-500/20 text-cyan-300' : 'text-slate-500 hover:bg-white/5'}`}
              >
                Symbols
              </button>
            </div>
            <button
              type="submit"
              disabled={searching}
              className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-white/5 border border-white/10 text-slate-300 text-sm font-medium hover:bg-white/10 disabled:opacity-40 transition-colors"
            >
              {searching ? <Loader2 size={14} className="animate-spin" /> : <Search size={14} />}
              Search
            </button>
          </form>
        </Card>
      )}

      {loading ? (
        <LoadingState label="Loading repositories..." />
      ) : error ? (
        <ErrorState message={error} onRetry={load} />
      ) : repos.length === 0 ? (
        <EmptyState title="No repositories connected" description="Connect a public GitHub repository above to get started." />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="space-y-3">
            {repos.map((repo) => (
              <Card
                key={repo.id}
                className={`p-4 cursor-pointer transition-colors ${selectedId === repo.id ? 'border-cyan-500/40' : ''}`}
                onClick={() => selectRepo(repo.id)}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-slate-200 truncate">{repo.owner}/{repo.name}</p>
                    <p className="text-xs text-slate-500 truncate">{repo.description || 'No description'}</p>
                    <div className="flex items-center gap-2 mt-2">
                      <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full border ${STATUS_STYLE[repo.last_sync_status] || STATUS_STYLE.never_synced}`}>
                        {repo.last_sync_status.replace('_', ' ')}
                      </span>
                      {repo.language && <span className="text-[10px] text-slate-500">{repo.language}</span>}
                      {repo.file_count > 0 && <span className="text-[10px] text-slate-500">{repo.file_count} files indexed</span>}
                    </div>
                    {repo.last_sync_status === 'error' && (
                      <p className="text-[11px] text-red-400 mt-1.5 flex items-center gap-1">
                        <AlertCircle size={11} /> {repo.last_sync_error}
                      </p>
                    )}
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      onClick={(e) => { e.stopPropagation(); handleSync(repo.id) }}
                      title="Sync"
                      className="p-1.5 rounded-lg text-slate-500 hover:text-cyan-400 hover:bg-white/5"
                    >
                      {syncingId === repo.id ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />}
                    </button>
                    <button
                      onClick={(e) => { e.stopPropagation(); selectRepo(repo.id); loadStats(repo.id) }}
                      title="Statistics"
                      className="p-1.5 rounded-lg text-slate-500 hover:text-violet-400 hover:bg-white/5"
                    >
                      <BarChart3 size={14} />
                    </button>
                    <a
                      href={`https://github.com/${repo.owner}/${repo.name}`}
                      target="_blank" rel="noreferrer"
                      onClick={(e) => e.stopPropagation()}
                      title="View on GitHub"
                      className="p-1.5 rounded-lg text-slate-500 hover:text-slate-300 hover:bg-white/5"
                    >
                      <ExternalLink size={14} />
                    </a>
                    <button
                      onClick={(e) => { e.stopPropagation(); handleDisconnect(repo.id) }}
                      title="Disconnect"
                      className="p-1.5 rounded-lg text-slate-500 hover:text-red-400 hover:bg-white/5"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>
              </Card>
            ))}
          </div>

          <Card className="p-4">
            {searchResults !== null ? (
              <div>
                <div className="flex items-center justify-between mb-2">
                  <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide">
                    {searchResults.length} result{searchResults.length === 1 ? '' : 's'}
                  </p>
                  <button onClick={() => setSearchResults(null)} className="text-xs text-cyan-400 hover:underline">
                    Clear
                  </button>
                </div>
                {searchResults.length === 0 ? (
                  <EmptyState title="No matches" description="Try a different search term." />
                ) : (
                  <>
                    <div className="space-y-2 max-h-96 overflow-auto">
                      {(searchMode === 'code'
                        ? searchResults.slice(resultsPage * PAGE_SIZE, (resultsPage + 1) * PAGE_SIZE)
                        : searchResults.slice(resultsPage * PAGE_SIZE, (resultsPage + 1) * PAGE_SIZE)
                      ).map((r, i) => searchMode === 'code' ? (
                        <button
                          key={i}
                          onClick={() => openFileAtLine(r.repository_id, r.path, r.line_number, searchQuery)}
                          className="w-full text-left p-2.5 rounded-lg border border-white/10 bg-white/[0.02] hover:border-cyan-500/30 transition-colors"
                        >
                          <p className="text-[11px] font-mono text-slate-500">{r.path}:{r.line_number}</p>
                          <p className="text-xs text-slate-300 font-mono truncate">
                            {highlightText(r.line_text, searchQuery)}
                          </p>
                        </button>
                      ) : (
                        <button
                          key={r.id}
                          onClick={() => openFileAtLine(r.repository_id, r.file_path, r.line_number, r.name)}
                          className="w-full flex items-center gap-2 p-2.5 rounded-lg border border-white/10 bg-white/[0.02] hover:border-violet-500/30 transition-colors text-left"
                        >
                          <Hash size={12} className="text-violet-400 shrink-0" />
                          <div className="min-w-0">
                            <p className="text-xs text-slate-200 font-mono truncate">{r.name}</p>
                            <p className="text-[10px] text-slate-500 truncate">{r.kind} · {r.file_path}:{r.line_number}</p>
                            {r.signature && <p className="text-[10px] text-slate-600 font-mono truncate">{r.signature}</p>}
                          </div>
                        </button>
                      ))}
                    </div>
                    <Pagination page={resultsPage} pageSize={PAGE_SIZE} total={searchResults.length} onPageChange={setResultsPage} />
                  </>
                )}
              </div>
            ) : stats ? (
              <div>
                <div className="flex items-center justify-between mb-3">
                  <p className="text-xs font-semibold text-slate-400 uppercase tracking-wide flex items-center gap-1.5">
                    <BarChart3 size={13} /> Repository statistics
                  </p>
                  <button onClick={() => setStats(null)} className="text-xs text-cyan-400 hover:underline">
                    View files
                  </button>
                </div>
                <div className="grid grid-cols-2 gap-3 mb-4">
                  <div className="p-3 rounded-lg border border-white/10 bg-white/[0.02]">
                    <p className="text-lg font-bold text-slate-200">{stats.file_count}</p>
                    <p className="text-[10px] text-slate-500">files indexed</p>
                  </div>
                  <div className="p-3 rounded-lg border border-white/10 bg-white/[0.02]">
                    <p className="text-lg font-bold text-slate-200">{stats.total_lines.toLocaleString()}</p>
                    <p className="text-[10px] text-slate-500">total lines</p>
                  </div>
                  <div className="p-3 rounded-lg border border-white/10 bg-white/[0.02]">
                    <p className="text-lg font-bold text-slate-200">{stats.symbol_count}</p>
                    <p className="text-[10px] text-slate-500">symbols indexed</p>
                  </div>
                  <div className="p-3 rounded-lg border border-white/10 bg-white/[0.02]">
                    <p className="text-lg font-bold text-slate-200">{(stats.total_size_bytes / 1024).toFixed(0)}KB</p>
                    <p className="text-[10px] text-slate-500">total size</p>
                  </div>
                </div>
                <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Languages</p>
                <div className="flex flex-wrap gap-1.5 mb-4">
                  {Object.entries(stats.language_breakdown).map(([lang, count]) => (
                    <span key={lang} className="text-[10px] px-2 py-0.5 rounded-full border border-white/10 text-slate-300 bg-white/5">
                      {lang} ({count})
                    </span>
                  ))}
                </div>
                <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Largest files</p>
                <div className="space-y-1">
                  {stats.largest_files.map((f) => (
                    <div key={f.path} className="flex items-center justify-between text-xs">
                      <span className="text-slate-300 font-mono truncate">{f.path}</span>
                      <span className="text-slate-500 shrink-0 ml-2">{f.lines_of_code} lines</span>
                    </div>
                  ))}
                </div>
              </div>
            ) : !selectedId ? (
              <EmptyState title="Select a repository" description="Choose a connected repository to browse its indexed files." />
            ) : filesLoading ? (
              <LoadingState label="Loading files..." />
            ) : selectedFile ? (
              <div>
                <button
                  onClick={() => { setSelectedFile(null); setHighlightLine(null); setHighlightTerm('') }}
                  className="text-xs text-cyan-400 mb-2 hover:underline"
                >
                  ← Back to file list
                </button>
                <p className="text-xs font-mono text-slate-400 mb-2">{selectedFile.path}</p>
                {fileContent ? (
                  <FileLineView content={fileContent} highlightLine={highlightLine} highlightTerm={highlightTerm} />
                ) : (
                  <p className="text-xs text-slate-500 italic">(binary or unindexed file — no content available)</p>
                )}
              </div>
            ) : files.length === 0 ? (
              <EmptyState title="No files indexed yet" description="Click the sync icon on a repository to index its files." />
            ) : (
              <>
                <div className="space-y-1 max-h-96 overflow-auto">
                  {files.slice(filesPage * PAGE_SIZE, (filesPage + 1) * PAGE_SIZE).map((f) => (
                    <button
                      key={f.id}
                      onClick={() => selectFile(f)}
                      className="w-full flex items-center gap-2 text-left px-2 py-1.5 rounded-lg hover:bg-white/5 text-xs"
                    >
                      <FileCode size={13} className="text-slate-500 shrink-0" />
                      <span className="text-slate-300 truncate">{f.path}</span>
                      {f.language && <span className="text-[10px] text-slate-600 ml-auto shrink-0">{f.language}</span>}
                    </button>
                  ))}
                </div>
                <Pagination page={filesPage} pageSize={PAGE_SIZE} total={files.length} onPageChange={setFilesPage} />
              </>
            )}
          </Card>
        </div>
      )}

      {!loading && !error && repos.length > 0 && selectedId && (
        <Card className="p-5">
          <h2 className="text-sm font-semibold text-slate-200 flex items-center gap-2 mb-4">
            <GitBranch size={15} className="text-cyan-400" /> Repository intelligence
          </h2>
          <IntelligencePanel
            repoId={selectedId}
            repo={repos.find((r) => r.id === selectedId)}
            activeFilePath={selectedFile?.path}
            onOpenFile={openFileAtLine}
          />
        </Card>
      )}
    </div>
  )
}
