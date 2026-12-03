import { useState, useCallback } from 'react'
import {
  Link2, Network, GitCommit, Flame, Users, Sparkles, Compass, Search, Loader2, FileCode, Waypoints,
  HeartPulse, GitCompare, Bot, ShieldAlert, Workflow, Zap,
} from 'lucide-react'
import LoadingState from '../LoadingState'
import EmptyState from '../EmptyState'
import CommitList from './CommitList'
import GraphEdgeList from './GraphEdgeList'
import HealthDashboard from './HealthDashboard'
import PredictionDashboard from './PredictionDashboard'
import DiffDashboard from './DiffDashboard'
import AssistantPanel from './AssistantPanel'
import MultiAgentPanel from './MultiAgentPanel'
import WorkflowsPanel from './WorkflowsPanel'
import * as repositoryService from '../../services/repositoryService'
import { useToast } from '../../hooks/useToast'

const TABS = [
  { id: 'references', label: 'References', icon: Link2 },
  { id: 'dependencies', label: 'Dependencies', icon: Network },
  { id: 'calls', label: 'Call graph', icon: Network },
  { id: 'contextgraph', label: 'Context graph', icon: Waypoints },
  { id: 'history', label: 'History', icon: GitCommit },
  { id: 'hotspots', label: 'Hotspots', icon: Flame },
  { id: 'contributors', label: 'Contributors', icon: Users },
  { id: 'semantic', label: 'Semantic search', icon: Sparkles },
  { id: 'ai', label: 'AI insights', icon: Sparkles },
  { id: 'navigate', label: 'Navigate', icon: Compass },
  { id: 'health', label: 'Health', icon: HeartPulse },
  { id: 'predictions', label: 'Predictions', icon: ShieldAlert },
  { id: 'diff', label: 'Diff', icon: GitCompare },
  { id: 'assistant', label: 'Assistant', icon: Bot },
  { id: 'agents', label: 'Multi-Agent', icon: Workflow },
  { id: 'workflows', label: 'Workflows', icon: Zap },
]

function InlineField({ value, onChange, placeholder, onSubmit, busy, buttonLabel = 'Go' }) {
  return (
    <form
      onSubmit={(e) => { e.preventDefault(); onSubmit() }}
      className="flex items-center gap-2 mb-3"
    >
      <input
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className="flex-1 bg-white/5 border border-white/10 rounded-lg px-3 py-1.5 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
      />
      <button
        type="submit"
        disabled={busy}
        className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25 disabled:opacity-40"
      >
        {busy ? <Loader2 size={12} className="animate-spin" /> : <Search size={12} />}
        {buttonLabel}
      </button>
    </form>
  )
}

export default function IntelligencePanel({ repoId, repo, activeFilePath, onOpenFile }) {
  const [activeTab, setActiveTab] = useState('references')
  const toast = useToast()

  // References
  const [refQuery, setRefQuery] = useState('')
  const [refResults, setRefResults] = useState(null)
  const [refLoading, setRefLoading] = useState(false)

  // Dependency graph
  const [depGraph, setDepGraph] = useState(null)
  const [depLoading, setDepLoading] = useState(false)

  // Call graph
  const [callGraph, setCallGraph] = useState(null)
  const [callLoading, setCallLoading] = useState(false)

  // Context graph (overview + neighbor drill-down)
  const [ctxGraph, setCtxGraph] = useState(null)
  const [ctxLoading, setCtxLoading] = useState(false)
  const [ctxSelectedNode, setCtxSelectedNode] = useState(null)
  const [ctxNeighbors, setCtxNeighbors] = useState(null)
  const [ctxNeighborsLoading, setCtxNeighborsLoading] = useState(false)
  const [ctxFilter, setCtxFilter] = useState('')

  // Context graph: shortest path between two nodes
  const [pathFrom, setPathFrom] = useState(null)
  const [pathTo, setPathTo] = useState(null)
  const [pathResult, setPathResult] = useState(null)
  const [pathLoading, setPathLoading] = useState(false)

  // Context graph: forward dependency chain for a file
  const [chainPath, setChainPath] = useState(activeFilePath || '')
  const [chainResult, setChainResult] = useState(null)
  const [chainLoading, setChainLoading] = useState(false)

  // Context graph: reverse impact (blast radius) graph for a file
  const [impactPath, setImpactPath] = useState(activeFilePath || '')
  const [impactResult, setImpactResult] = useState(null)
  const [impactLoading, setImpactLoading] = useState(false)

  // File history
  const [historyPath, setHistoryPath] = useState(activeFilePath || '')
  const [history, setHistory] = useState(null)
  const [historyLoading, setHistoryLoading] = useState(false)

  // Commit analysis (hotspots + contributors + recent changes)
  const [analysis, setAnalysis] = useState(null)
  const [analysisLoading, setAnalysisLoading] = useState(false)
  const [syncingCommits, setSyncingCommits] = useState(false)

  // Semantic search
  const [semanticQuery, setSemanticQuery] = useState('')
  const [semanticResults, setSemanticResults] = useState(null)
  const [semanticLoading, setSemanticLoading] = useState(false)

  // AI insights
  const [aiPath, setAiPath] = useState(activeFilePath || '')
  const [fileSummary, setFileSummary] = useState(null)
  const [relatedFiles, setRelatedFiles] = useState(null)
  const [impactedFiles, setImpactedFiles] = useState(null)
  const [aiLoading, setAiLoading] = useState(false)

  // Navigate
  const [navQuery, setNavQuery] = useState('')
  const [navResult, setNavResult] = useState(null)
  const [navLoading, setNavLoading] = useState(false)

  // Health dashboard
  const [health, setHealth] = useState(null)
  const [healthLoading, setHealthLoading] = useState(false)

  // Incident prediction dashboard
  const [prediction, setPrediction] = useState(null)
  const [predictionLoading, setPredictionLoading] = useState(false)

  const runReferences = useCallback(async () => {
    if (refQuery.trim().length < 1) return
    setRefLoading(true)
    try {
      setRefResults(await repositoryService.findReferences(refQuery.trim(), repoId))
    } catch (err) {
      toast.error(err.message || 'Reference search failed')
    } finally {
      setRefLoading(false)
    }
  }, [refQuery, repoId, toast])

  const loadDependencies = useCallback(async () => {
    setDepLoading(true)
    try {
      setDepGraph(await repositoryService.getDependencyGraph(repoId))
    } catch (err) {
      toast.error(err.message || 'Failed to load dependency graph')
    } finally {
      setDepLoading(false)
    }
  }, [repoId, toast])

  const loadCalls = useCallback(async () => {
    setCallLoading(true)
    try {
      setCallGraph(await repositoryService.getCallGraph(repoId))
    } catch (err) {
      toast.error(err.message || 'Failed to load call graph')
    } finally {
      setCallLoading(false)
    }
  }, [repoId, toast])

  const loadContextGraph = useCallback(async () => {
    setCtxLoading(true)
    try {
      setCtxGraph(await repositoryService.getGraphOverview(repoId))
    } catch (err) {
      toast.error(err.message || 'Failed to load context graph')
    } finally {
      setCtxLoading(false)
    }
  }, [repoId, toast])

  const selectContextNode = useCallback(async (node) => {
    setCtxSelectedNode(node)
    setCtxNeighborsLoading(true)
    try {
      setCtxNeighbors(await repositoryService.getGraphNeighbors(repoId, node.id, 1))
    } catch (err) {
      toast.error(err.message || 'Failed to load neighbors')
    } finally {
      setCtxNeighborsLoading(false)
    }
  }, [repoId, toast])

  const runShortestPath = useCallback(async () => {
    if (!pathFrom || !pathTo) return
    setPathLoading(true)
    try {
      setPathResult(await repositoryService.getGraphShortestPath(repoId, pathFrom.id, pathTo.id))
    } catch (err) {
      toast.error(err.message || 'Failed to find a path')
    } finally {
      setPathLoading(false)
    }
  }, [pathFrom, pathTo, repoId, toast])

  const runDependencyChain = useCallback(async () => {
    if (!chainPath.trim()) return
    setChainLoading(true)
    try {
      setChainResult(await repositoryService.getDependencyChain(repoId, chainPath.trim()))
    } catch (err) {
      toast.error(err.message || 'Failed to trace dependency chain')
    } finally {
      setChainLoading(false)
    }
  }, [chainPath, repoId, toast])

  const runImpactGraph = useCallback(async () => {
    if (!impactPath.trim()) return
    setImpactLoading(true)
    try {
      setImpactResult(await repositoryService.getImpactGraph(repoId, impactPath.trim()))
    } catch (err) {
      toast.error(err.message || 'Failed to trace impact graph')
    } finally {
      setImpactLoading(false)
    }
  }, [impactPath, repoId, toast])

  const runHistory = useCallback(async () => {
    if (!historyPath.trim()) return
    setHistoryLoading(true)
    try {
      setHistory(await repositoryService.getFileHistory(repoId, historyPath.trim()))
    } catch (err) {
      toast.error(err.message || 'Failed to load file history')
    } finally {
      setHistoryLoading(false)
    }
  }, [historyPath, repoId, toast])

  const loadAnalysis = useCallback(async () => {
    setAnalysisLoading(true)
    try {
      setAnalysis(await repositoryService.getCommitAnalysis(repoId))
    } catch (err) {
      toast.error(err.message || 'Failed to load commit analysis')
    } finally {
      setAnalysisLoading(false)
    }
  }, [repoId, toast])

  async function handleSyncCommits() {
    setSyncingCommits(true)
    try {
      const result = await repositoryService.syncCommitHistory(repoId)
      toast.success(`Synced commit history for ${result.files_synced} files`)
      await loadAnalysis()
    } catch (err) {
      toast.error(err.message || 'Commit history sync failed')
    } finally {
      setSyncingCommits(false)
    }
  }

  const runSemanticSearch = useCallback(async () => {
    if (semanticQuery.trim().length < 2) {
      toast.error('Enter at least 2 characters to search')
      return
    }
    setSemanticLoading(true)
    try {
      setSemanticResults(await repositoryService.semanticSearch(semanticQuery.trim(), repoId))
    } catch (err) {
      toast.error(err.message || 'Semantic search failed')
    } finally {
      setSemanticLoading(false)
    }
  }, [semanticQuery, repoId, toast])

  const runAiInsights = useCallback(async () => {
    if (!aiPath.trim()) return
    setAiLoading(true)
    try {
      const [summary, related, impacted] = await Promise.all([
        repositoryService.getFileSummary(repoId, aiPath.trim()),
        repositoryService.getRelatedFiles(repoId, aiPath.trim()),
        repositoryService.getImpactedFiles(repoId, aiPath.trim()),
      ])
      setFileSummary(summary)
      setRelatedFiles(related)
      setImpactedFiles(impacted)
    } catch (err) {
      toast.error(err.message || 'Failed to load AI insights')
    } finally {
      setAiLoading(false)
    }
  }, [aiPath, repoId, toast])

  const runNavigate = useCallback(async () => {
    if (!navQuery.trim()) return
    setNavLoading(true)
    try {
      setNavResult(await repositoryService.navigateRepository(repoId, navQuery.trim()))
    } catch (err) {
      toast.error(err.message || 'Navigation query failed')
    } finally {
      setNavLoading(false)
    }
  }, [navQuery, repoId, toast])

  const loadHealth = useCallback(async () => {
    setHealthLoading(true)
    try {
      setHealth(await repositoryService.getRepositoryHealth(repoId))
    } catch (err) {
      toast.error(err.message || 'Failed to load repository health')
    } finally {
      setHealthLoading(false)
    }
  }, [repoId, toast])

  const loadPrediction = useCallback(async () => {
    setPredictionLoading(true)
    try {
      setPrediction(await repositoryService.getPredictionDashboard(repoId))
    } catch (err) {
      toast.error(err.message || 'Failed to load incident predictions')
    } finally {
      setPredictionLoading(false)
    }
  }, [repoId, toast])

  function selectTab(tabId) {
    setActiveTab(tabId)
    if (tabId === 'dependencies' && !depGraph) loadDependencies()
    if (tabId === 'calls' && !callGraph) loadCalls()
    if (tabId === 'contextgraph' && !ctxGraph) loadContextGraph()
    if (tabId === 'hotspots' && !analysis) loadAnalysis()
    if (tabId === 'contributors' && !analysis) loadAnalysis()
    if (tabId === 'health' && !health) loadHealth()
    if (tabId === 'predictions' && !prediction) loadPrediction()
  }

  return (
    <div data-testid="intelligence-panel">
      <div className="flex flex-wrap gap-1 mb-4 border-b border-white/10 pb-2">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            onClick={() => selectTab(tab.id)}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-[11px] font-medium transition-colors ${
              activeTab === tab.id ? 'bg-cyan-500/20 text-cyan-300' : 'text-slate-500 hover:bg-white/5'
            }`}
          >
            <tab.icon size={12} />
            {tab.label}
          </button>
        ))}
      </div>

      {activeTab === 'references' && (
        <div>
          <InlineField
            value={refQuery} onChange={setRefQuery} onSubmit={runReferences} busy={refLoading}
            placeholder="Symbol name, e.g. process_payment" buttonLabel="Find"
          />
          {refLoading ? <LoadingState label="Searching..." /> : refResults === null ? (
            <p className="text-xs text-slate-500 italic">Search for a symbol name to find every reference to it across indexed files.</p>
          ) : refResults.length === 0 ? (
            <EmptyState title="No references found" description="Try a different symbol name." />
          ) : (
            <div className="space-y-1.5 max-h-96 overflow-auto">
              {refResults.map((r, i) => (
                <button
                  key={i}
                  onClick={() => onOpenFile(r.repository_id, r.path, r.line_number, refQuery)}
                  className="w-full text-left p-2 rounded-lg border border-white/10 bg-white/[0.02] hover:border-cyan-500/30 transition-colors"
                >
                  <p className="text-[11px] font-mono text-slate-500">
                    {r.path}:{r.line_number} {r.is_declaration && <span className="text-emerald-400">· declaration</span>}
                  </p>
                  <p className="text-xs text-slate-300 font-mono truncate">{r.line_text}</p>
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {activeTab === 'dependencies' && (
        depLoading ? <LoadingState label="Loading dependency graph..." /> : !depGraph ? null : (
          <div>
            <p className="text-[11px] text-slate-500 mb-2">
              {depGraph.nodes.length} files · {depGraph.edges.length} resolved dependencies
              {depGraph.unresolved_count > 0 && ` · ${depGraph.unresolved_count} unresolved (third-party) imports`}
            </p>
            <GraphEdgeList
              edges={depGraph.edges}
              emptyLabel="No resolved dependencies between indexed files."
              renderSource={(e) => depGraph.nodes.find((n) => n.id === e.source)?.path || e.source}
              renderTarget={(e) => depGraph.nodes.find((n) => n.id === e.target)?.path || e.target}
              renderMeta={(e) => e.import_raw}
              onSelect={(e) => {
                const target = depGraph.nodes.find((n) => n.id === e.target)
                if (target) onOpenFile(repoId, target.path, null, '')
              }}
            />
          </div>
        )
      )}

      {activeTab === 'calls' && (
        callLoading ? <LoadingState label="Loading call graph..." /> : !callGraph ? null : (
          <div>
            <p className="text-[11px] text-slate-500 mb-2">
              {callGraph.nodes.length} symbols · {callGraph.edges.length} detected calls
            </p>
            <GraphEdgeList
              edges={callGraph.edges}
              emptyLabel="No call relationships detected (unsupported language, or no calls between indexed symbols)."
              renderSource={(e) => callGraph.nodes.find((n) => n.id === e.source)?.name || e.source}
              renderTarget={(e) => callGraph.nodes.find((n) => n.id === e.target)?.name || e.callee_name}
              renderMeta={(e) => `line ${e.line_number}`}
              onSelect={(e) => {
                const target = callGraph.nodes.find((n) => n.id === e.target)
                if (target) onOpenFile(repoId, target.file_path, e.line_number, e.callee_name)
              }}
            />
          </div>
        )
      )}

      {activeTab === 'contextgraph' && (
        ctxLoading ? <LoadingState label="Loading context graph..." /> : !ctxGraph ? null : (
          <div>
            <p className="text-[11px] text-slate-500 mb-2">
              {ctxGraph.file_count} files · {ctxGraph.symbol_count} symbols · {ctxGraph.edges.length} edges
              {ctxGraph.truncated && ' · (symbol nodes truncated for display)'}
            </p>
            <input
              value={ctxFilter}
              onChange={(e) => setCtxFilter(e.target.value)}
              placeholder="Filter nodes by name..."
              className="w-full mb-2 bg-white/5 border border-white/10 rounded-lg px-3 py-1.5 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
            />
            <div className="grid grid-cols-2 gap-3">
              <div className="max-h-96 overflow-auto space-y-1">
                {ctxGraph.nodes
                  .filter((n) => !ctxFilter.trim() || n.label.toLowerCase().includes(ctxFilter.trim().toLowerCase()))
                  .slice(0, 200)
                  .map((n) => (
                    <button
                      key={n.id}
                      onClick={() => selectContextNode(n)}
                      className={`w-full text-left p-1.5 rounded-lg border text-[11px] font-mono truncate transition-colors ${
                        ctxSelectedNode?.id === n.id
                          ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300'
                          : 'border-white/10 bg-white/[0.02] text-slate-300 hover:border-cyan-500/30'
                      }`}
                    >
                      {n.type === 'file' ? <FileCode size={10} className="inline mr-1" /> : <Waypoints size={10} className="inline mr-1" />}
                      {n.label}
                    </button>
                  ))}
              </div>
              <div>
                {!ctxSelectedNode ? (
                  <p className="text-xs text-slate-500 italic">Select a node to see its direct neighbors (dependency + call edges combined).</p>
                ) : ctxNeighborsLoading ? (
                  <LoadingState label="Loading neighbors..." />
                ) : (
                  <div>
                    <p className="text-[11px] text-slate-400 mb-2">
                      Neighbors of <span className="text-cyan-300 font-mono">{ctxSelectedNode.label}</span>
                    </p>
                    {!ctxNeighbors || ctxNeighbors.neighbors.length === 0 ? (
                      <p className="text-[11px] text-slate-600 italic">No directly connected nodes.</p>
                    ) : (
                      <div className="space-y-1 max-h-80 overflow-auto">
                        {ctxNeighbors.neighbors.map((n) => (
                          <button
                            key={n.id}
                            onClick={() => n.type === 'file' && onOpenFile(repoId, n.label, null, '')}
                            className="w-full text-left p-1.5 rounded-lg border border-white/10 bg-white/[0.02] hover:border-cyan-500/30 text-[11px] font-mono text-slate-300 truncate"
                          >
                            {n.label} <span className="text-slate-600">({n.type})</span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>

            <div className="mt-4 pt-4 border-t border-white/10 grid grid-cols-1 md:grid-cols-3 gap-4">
              <div>
                <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">
                  Shortest path
                </p>
                <div className="space-y-1.5 mb-2">
                  <div className="flex items-center gap-1.5">
                    <span className="text-[10px] text-slate-500 w-7 shrink-0">From</span>
                    <span className="flex-1 text-[11px] font-mono text-slate-300 truncate">{pathFrom?.label || '—'}</span>
                    <button
                      onClick={() => setPathFrom(ctxSelectedNode)}
                      disabled={!ctxSelectedNode}
                      className="text-[10px] text-cyan-400 hover:underline disabled:opacity-30 disabled:no-underline shrink-0"
                    >
                      use selected
                    </button>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="text-[10px] text-slate-500 w-7 shrink-0">To</span>
                    <span className="flex-1 text-[11px] font-mono text-slate-300 truncate">{pathTo?.label || '—'}</span>
                    <button
                      onClick={() => setPathTo(ctxSelectedNode)}
                      disabled={!ctxSelectedNode}
                      className="text-[10px] text-cyan-400 hover:underline disabled:opacity-30 disabled:no-underline shrink-0"
                    >
                      use selected
                    </button>
                  </div>
                </div>
                <button
                  onClick={runShortestPath}
                  disabled={!pathFrom || !pathTo || pathLoading}
                  className="w-full flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-cyan-500/15 border border-cyan-500/30 text-cyan-300 text-xs font-medium hover:bg-cyan-500/25 disabled:opacity-40 mb-2"
                >
                  {pathLoading ? <Loader2 size={12} className="animate-spin" /> : <Waypoints size={12} />}
                  Find path
                </button>
                <p className="text-[10px] text-slate-600 italic mb-2">
                  Select a node on the left, then "use selected" to set each end.
                </p>
                {pathResult && (
                  pathResult.found ? (
                    <div className="space-y-1">
                      {pathResult.path.map((n, i) => (
                        <div key={n.id} className="flex items-center gap-1.5 min-w-0">
                          {i > 0 && <span className="text-slate-600 shrink-0">↓</span>}
                          <button
                            onClick={() => n.type === 'file' && onOpenFile(repoId, n.label, null, '')}
                            className="flex-1 text-left p-1.5 rounded-lg border border-white/10 bg-white/[0.02] hover:border-cyan-500/30 text-[11px] font-mono text-slate-300 truncate"
                          >
                            {n.label} <span className="text-slate-600">({n.type})</span>
                          </button>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-[11px] text-slate-600 italic">No path — these nodes aren't connected.</p>
                  )
                )}
              </div>

              <div>
                <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">
                  Dependency chain
                </p>
                <InlineField
                  value={chainPath} onChange={setChainPath} onSubmit={runDependencyChain} busy={chainLoading}
                  placeholder="File path" buttonLabel="Trace"
                />
                {!chainResult ? (
                  <p className="text-[11px] text-slate-600 italic">Transitively, what this file depends on.</p>
                ) : chainResult.chain.length <= 1 ? (
                  <p className="text-[11px] text-slate-600 italic">No resolved dependencies from this file.</p>
                ) : (
                  <div className="space-y-1 max-h-72 overflow-auto">
                    {chainResult.chain.filter((c) => c.depth > 0).map((c) => (
                      <button
                        key={c.file_id}
                        onClick={() => onOpenFile(repoId, c.path, null, '')}
                        className="w-full flex items-center justify-between text-left p-1.5 rounded-lg border border-white/10 bg-white/[0.02] hover:border-cyan-500/30 text-[11px]"
                      >
                        <span className="font-mono text-slate-300 truncate">{c.path}</span>
                        <span className="text-slate-500 shrink-0 ml-2">depth {c.depth}</span>
                      </button>
                    ))}
                    {chainResult.max_depth_reached && (
                      <p className="text-[10px] text-slate-600 italic">Max depth reached — chain may continue further.</p>
                    )}
                  </div>
                )}
              </div>

              <div>
                <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">
                  Impact graph (blast radius)
                </p>
                <InlineField
                  value={impactPath} onChange={setImpactPath} onSubmit={runImpactGraph} busy={impactLoading}
                  placeholder="File path" buttonLabel="Trace"
                />
                {!impactResult ? (
                  <p className="text-[11px] text-slate-600 italic">Transitively, what depends on this file.</p>
                ) : impactResult.nodes.length <= 1 ? (
                  <p className="text-[11px] text-slate-600 italic">Nothing else depends on this file.</p>
                ) : (
                  <div className="space-y-1 max-h-72 overflow-auto">
                    {impactResult.nodes.filter((n) => n.depth > 0).map((n) => (
                      <button
                        key={n.file_id}
                        onClick={() => onOpenFile(repoId, n.path, null, '')}
                        className="w-full flex items-center justify-between text-left p-1.5 rounded-lg border border-white/10 bg-white/[0.02] hover:border-orange-500/30 text-[11px]"
                      >
                        <span className="font-mono text-slate-300 truncate">{n.path}</span>
                        <span className="text-slate-500 shrink-0 ml-2">{n.depth} hop{n.depth === 1 ? '' : 's'}</span>
                      </button>
                    ))}
                    {impactResult.max_depth_reached && (
                      <p className="text-[10px] text-slate-600 italic">Max depth reached — blast radius may extend further.</p>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>
        )
      )}

      {activeTab === 'history' && (
        <div>
          <InlineField
            value={historyPath} onChange={setHistoryPath} onSubmit={runHistory} busy={historyLoading}
            placeholder="File path, e.g. app/main.py" buttonLabel="Load"
          />
          {historyLoading ? <LoadingState label="Loading history..." /> : (
            <CommitList commits={history} />
          )}
        </div>
      )}

      {activeTab === 'hotspots' && (
        <div>
          <div className="flex items-center justify-between mb-3">
            <p className="text-[11px] text-slate-500">Most frequently modified indexed files (from cached commit history).</p>
            <button
              onClick={handleSyncCommits}
              disabled={syncingCommits}
              className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white/5 border border-white/10 text-slate-300 text-[11px] font-medium hover:bg-white/10 disabled:opacity-40 shrink-0"
            >
              {syncingCommits ? <Loader2 size={11} className="animate-spin" /> : <GitCommit size={11} />}
              Sync commit history
            </button>
          </div>
          {analysisLoading ? <LoadingState label="Loading hotspots..." /> : !analysis || analysis.hotspots.length === 0 ? (
            <EmptyState title="No commit history cached" description="Click 'Sync commit history' above to fetch it from GitHub." />
          ) : (
            <div className="space-y-1.5">
              {analysis.hotspots.map((h) => (
                <button
                  key={h.path}
                  onClick={() => onOpenFile(repoId, h.path, null, '')}
                  className="w-full flex items-center justify-between p-2 rounded-lg border border-white/10 bg-white/[0.02] hover:border-orange-500/30 transition-colors text-left"
                >
                  <span className="text-xs text-slate-300 font-mono truncate flex items-center gap-1.5">
                    <Flame size={12} className="text-orange-400 shrink-0" /> {h.path}
                  </span>
                  <span className="text-[10px] text-slate-500 shrink-0 ml-2">{h.commit_count} commits</span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {activeTab === 'contributors' && (
        analysisLoading ? <LoadingState label="Loading contributors..." /> : !analysis || analysis.contributors.length === 0 ? (
          <EmptyState title="No commit history cached" description="Sync commit history from the Hotspots tab first." />
        ) : (
          <div className="space-y-1.5">
            {analysis.contributors.map((c) => (
              <div key={c.author_email || c.author_name} className="flex items-center justify-between p-2.5 rounded-lg border border-white/10 bg-white/[0.02]">
                <div className="flex items-center gap-2 min-w-0">
                  <Users size={13} className="text-violet-400 shrink-0" />
                  <div className="min-w-0">
                    <p className="text-xs text-slate-200 truncate">{c.author_name}</p>
                    <p className="text-[10px] text-slate-500 truncate">{c.author_email}</p>
                  </div>
                </div>
                <div className="text-right shrink-0 ml-2">
                  <p className="text-xs text-slate-300">{c.commit_count} commits</p>
                  <p className="text-[10px] text-slate-500">{c.files_touched} files</p>
                </div>
              </div>
            ))}
          </div>
        )
      )}

      {activeTab === 'semantic' && (
        <div>
          <InlineField
            value={semanticQuery} onChange={setSemanticQuery} onSubmit={runSemanticSearch} busy={semanticLoading}
            placeholder="Describe what you're looking for, e.g. 'password validation logic'" buttonLabel="Search"
          />
          {semanticLoading ? <LoadingState label="Searching..." /> : semanticResults === null ? (
            <p className="text-xs text-slate-500 italic">Natural-language search — hybrid lexical + semantic ranking.</p>
          ) : semanticResults.length === 0 ? (
            <EmptyState title="No matches" description="Try describing the code differently." />
          ) : (
            <div className="space-y-1.5 max-h-96 overflow-auto">
              {semanticResults.map((r) => (
                <button
                  key={r.file_id}
                  onClick={() => onOpenFile(r.repository_id, r.path, null, '')}
                  className="w-full text-left p-2.5 rounded-lg border border-white/10 bg-white/[0.02] hover:border-cyan-500/30 transition-colors"
                >
                  <div className="flex items-center justify-between">
                    <p className="text-xs text-slate-200 font-mono truncate flex items-center gap-1.5">
                      <FileCode size={12} className="text-slate-500 shrink-0" /> {r.path}
                    </p>
                    <span className="text-[10px] text-slate-500 shrink-0 ml-2">score {r.score.toFixed(2)}</span>
                  </div>
                  {r.snippet && <p className="text-[11px] text-slate-500 font-mono truncate mt-1">{r.snippet}</p>}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {activeTab === 'ai' && (
        <div>
          <InlineField
            value={aiPath} onChange={setAiPath} onSubmit={runAiInsights} busy={aiLoading}
            placeholder="File path, e.g. app/main.py" buttonLabel="Analyze"
          />
          {aiLoading ? <LoadingState label="Analyzing..." /> : !fileSummary ? (
            <p className="text-xs text-slate-500 italic">Enter a file path to get a heuristic summary, related files, and impacted files.</p>
          ) : (
            <div className="space-y-4">
              <div>
                <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
                  <Sparkles size={11} /> Summary
                </p>
                <p className="text-xs text-slate-300 leading-relaxed">{fileSummary.summary}</p>
                {fileSummary.documentation && (
                  <p className="text-[11px] text-slate-500 italic mt-1.5">"{fileSummary.documentation}"</p>
                )}
              </div>
              <div>
                <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Related files</p>
                {relatedFiles && relatedFiles.length > 0 ? (
                  <div className="space-y-1">
                    {relatedFiles.map((f) => (
                      <button
                        key={f.file_id}
                        onClick={() => onOpenFile(repoId, f.path, null, '')}
                        className="w-full flex items-center justify-between text-left text-xs px-2 py-1 rounded hover:bg-white/5"
                      >
                        <span className="text-slate-300 font-mono truncate">{f.path}</span>
                        <span className="text-[10px] text-slate-500 shrink-0 ml-2">{f.relationship}</span>
                      </button>
                    ))}
                  </div>
                ) : <p className="text-[11px] text-slate-600 italic">None detected.</p>}
              </div>
              <div>
                <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wide mb-1.5">Impacted files (if this changes)</p>
                {impactedFiles && impactedFiles.length > 0 ? (
                  <div className="space-y-1">
                    {impactedFiles.map((f) => (
                      <button
                        key={f.file_id}
                        onClick={() => onOpenFile(repoId, f.path, null, '')}
                        className="w-full flex items-center justify-between text-left text-xs px-2 py-1 rounded hover:bg-white/5"
                      >
                        <span className="text-slate-300 font-mono truncate">{f.path}</span>
                        <span className="text-[10px] text-slate-500 shrink-0 ml-2">{f.hops} hop{f.hops === 1 ? '' : 's'}</span>
                      </button>
                    ))}
                  </div>
                ) : <p className="text-[11px] text-slate-600 italic">None detected.</p>}
              </div>
            </div>
          )}
        </div>
      )}

      {activeTab === 'navigate' && (
        <div>
          <InlineField
            value={navQuery} onChange={setNavQuery} onSubmit={runNavigate} busy={navLoading}
            placeholder="e.g. 'where is process_payment defined' or 'what calls helper'" buttonLabel="Ask"
          />
          {navLoading ? <LoadingState label="Searching..." /> : !navResult ? (
            <p className="text-xs text-slate-500 italic">Ask where something is defined, what calls it, or find a file by name.</p>
          ) : (
            <div>
              <p className="text-[11px] text-slate-500 mb-2">Intent: <span className="text-cyan-400">{navResult.intent}</span></p>
              {navResult.note && <p className="text-xs text-slate-500 italic mb-2">{navResult.note}</p>}
              {navResult.results.length > 0 && (
                <div className="space-y-1.5">
                  {navResult.results.map((r, i) => (
                    <button
                      key={i}
                      onClick={() => (r.file_path || r.path) && onOpenFile(repoId, r.file_path || r.path, r.line_number, navResult.target)}
                      className="w-full text-left p-2 rounded-lg border border-white/10 bg-white/[0.02] hover:border-cyan-500/30 transition-colors"
                    >
                      <p className="text-xs text-slate-200 font-mono truncate">{r.name || r.path || r.caller}</p>
                      <p className="text-[10px] text-slate-500 truncate">
                        {[r.kind, r.file_path, r.line_number].filter(Boolean).join(' · ')}
                      </p>
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {activeTab === 'health' && (
        <HealthDashboard
          health={health} loading={healthLoading} repoId={repoId} onOpenFile={onOpenFile}
          onRefresh={loadHealth} refreshing={healthLoading}
        />
      )}

      {activeTab === 'predictions' && (
        <PredictionDashboard
          prediction={prediction} loading={predictionLoading} repoId={repoId} onOpenFile={onOpenFile}
          onRefresh={loadPrediction} refreshing={predictionLoading}
        />
      )}

      {activeTab === 'diff' && (
        <DiffDashboard repoId={repoId} repo={repo} onOpenFile={onOpenFile} />
      )}

      {activeTab === 'assistant' && (
        <AssistantPanel repoId={repoId} onOpenFile={onOpenFile} />
      )}

      {activeTab === 'agents' && (
        <MultiAgentPanel repoId={repoId} />
      )}

      {activeTab === 'workflows' && (
        <WorkflowsPanel repoId={repoId} />
      )}
    </div>
  )
}
