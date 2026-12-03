import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.integrations import github
from app.models import CallEdge, CodeFile, FileDependency, Repository, Symbol
from app.schemas import (
    CallGraphEdgeOut, CallGraphNodeOut, CallGraphOut, CodeFileContentOut, CodeFileOut,
    CodeSearchResultOut, CommitAnalysisOut, CommitHotspotOut, ContextGraphNeighborsOut,
    ContextGraphOverviewOut, ContextGraphPathOut, ContributorStatOut, DependencyChainOut,
    DependencyGraphEdgeOut, DependencyGraphNodeOut, DependencyGraphOut, ExplainCodeOut,
    ExplainCodeRequest, FileCommitOut, FileSummaryOut, ImpactedFileOut, ImpactGraphOut,
    NavigateResultOut, RecentChangeOut, ReferenceResultOut, RelatedFileOut,
    RepositoryConnectRequest, RepositoryHealthOut, RepositoryOut, RepositoryStatsOut,
    SemanticSearchResultOut, SymbolOut, SymbolSummaryOut,
)
from app.security import get_current_user_obj
from app.services import (
    code_intelligence, commit_history, context_graph, references, repository_health, semantic_search,
)
from app.services.repository_sync import sync_repository

router = APIRouter(prefix="/api/repositories", tags=["repositories"])
logger = logging.getLogger("logguardian.repositories")


def _org_repo_ids(db: Session, organization_id: str | None) -> list[str]:
    return [r.id for r in db.query(Repository.id).filter(Repository.organization_id == organization_id).all()]


@router.post("", response_model=RepositoryOut, status_code=201)
async def connect_repository(
    payload: RepositoryConnectRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_obj),
):
    existing = (
        db.query(Repository)
        .filter(Repository.owner == payload.owner, Repository.name == payload.name,
                Repository.organization_id == user.organization_id)
        .first()
    )
    if existing:
        raise HTTPException(status_code=409, detail=f"{payload.owner}/{payload.name} is already connected.")

    try:
        meta = await github.fetch_repo_metadata(payload.owner, payload.name)
    except github.GitHubError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    repo = Repository(
        organization_id=user.organization_id,
        provider="github",
        owner=payload.owner,
        name=payload.name,
        default_branch=payload.branch or meta.get("default_branch", "main"),
        description=(meta.get("description") or "")[:2000],
        language=meta.get("language") or "",
        connected_by=user.id,
    )
    db.add(repo)
    db.commit()
    db.refresh(repo)
    return repo


@router.get("", response_model=list[RepositoryOut])
def list_repositories(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    return db.query(Repository).filter(Repository.organization_id == user.organization_id).all()


# --- Static-path routes must be registered before the /{repo_id} catch-all
# below, or FastAPI would match e.g. GET /search as repo_id="search". ---

@router.get("/search", response_model=list[CodeSearchResultOut])
def search_code(
    q: str = Query(..., min_length=2, max_length=200),
    repository_id: str | None = None,
    limit: int = Query(default=50, le=200),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_obj),
):
    """Case-insensitive substring search across indexed file content, scoped
    to the caller's organization (or one repository within it)."""
    if repository_id:
        _get_repo_or_404(repository_id, db, user.organization_id)
        repo_ids = [repository_id]
    else:
        repo_ids = _org_repo_ids(db, user.organization_id)
    return [CodeSearchResultOut(**r) for r in code_intelligence.search_code(db, repo_ids, q, limit=limit)]


@router.get("/symbols/search", response_model=list[SymbolOut])
def search_symbols(
    q: str = Query(..., min_length=1, max_length=200),
    repository_id: str | None = None,
    kind: str | None = None,
    limit: int = Query(default=50, le=200),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_obj),
):
    """Cross-file symbol search — function/class/method declarations matched
    by name (case-insensitive substring), across the caller's organization
    or one repository."""
    if repository_id:
        _get_repo_or_404(repository_id, db, user.organization_id)
        repo_ids = [repository_id]
    else:
        repo_ids = _org_repo_ids(db, user.organization_id)
    return [SymbolOut(**r) for r in code_intelligence.search_symbols(db, repo_ids, q, kind=kind, limit=limit)]


@router.get("/references", response_model=list[ReferenceResultOut])
def cross_reference_search(
    symbol: str = Query(..., min_length=1, max_length=200),
    repository_id: str | None = None,
    limit: int = Query(default=200, le=500),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_obj),
):
    """Cross-reference search: every line across indexed files that
    references `symbol` by name (whole-word match), scoped to one
    repository or the caller's whole organization."""
    if repository_id:
        _get_repo_or_404(repository_id, db, user.organization_id)
        repo_ids = [repository_id]
    else:
        repo_ids = _org_repo_ids(db, user.organization_id)
    return references.find_references(db, repo_ids, symbol, limit=limit)


@router.get("/search/semantic", response_model=list[SemanticSearchResultOut])
def semantic_code_search(
    q: str = Query(..., min_length=2, max_length=300),
    repository_id: str | None = None,
    limit: int = Query(default=20, le=100),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_obj),
):
    """Natural-language code search: hybrid lexical + hashed-vector
    semantic ranking (see app/services/semantic_search.py). Embeddings are
    computed lazily and cached, keyed off each file's last index time."""
    if repository_id:
        _get_repo_or_404(repository_id, db, user.organization_id)
        repo_ids = [repository_id]
    else:
        repo_ids = _org_repo_ids(db, user.organization_id)
    return semantic_search.semantic_search(db, repo_ids, q, limit=limit)


@router.post("/explain", response_model=ExplainCodeOut)
def explain_code_snippet(payload: ExplainCodeRequest, user=Depends(get_current_user_obj)):
    """Heuristic plain-English explanation of an arbitrary code snippet —
    does not require the snippet to belong to an indexed repository."""
    if not payload.code.strip():
        raise HTTPException(status_code=422, detail="code must not be empty")
    return code_intelligence.explain_code(payload.code, payload.language or "")


@router.get("/symbols/{symbol_id}/references", response_model=list[ReferenceResultOut])
def symbol_references(symbol_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Cross-reference search anchored to a specific symbol (resolves its
    name, then searches across its repository)."""
    symbol = (
        db.query(Symbol)
        .join(Repository, Symbol.repository_id == Repository.id)
        .filter(Symbol.id == symbol_id, Repository.organization_id == user.organization_id)
        .first()
    )
    if not symbol:
        raise HTTPException(status_code=404, detail="Symbol not found")
    return references.find_references(db, [symbol.repository_id], symbol.name)


@router.get("/symbols/{symbol_id}/summary", response_model=SymbolSummaryOut)
def symbol_summary(symbol_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    symbol = (
        db.query(Symbol)
        .join(Repository, Symbol.repository_id == Repository.id)
        .filter(Symbol.id == symbol_id, Repository.organization_id == user.organization_id)
        .first()
    )
    if not symbol:
        raise HTTPException(status_code=404, detail="Symbol not found")
    return code_intelligence.summarize_symbol(db, symbol)


@router.get("/{repo_id}", response_model=RepositoryOut)
def get_repository(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    return repo


@router.post("/{repo_id}/sync", response_model=RepositoryOut)
async def sync_repository_endpoint(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    result = await sync_repository(db, repo)
    try:
        from app.services import workflow_engine
        workflow_engine.fire_event_triggers(db, repo, "repository_sync", {"file_count": repo.file_count})
    except Exception:  # noqa: BLE001 - a workflow trigger failure must never break a sync
        logger.exception("repository_sync workflow-trigger evaluation failed for repo %s", repo.id)
    return result


@router.delete("/{repo_id}", status_code=204)
def disconnect_repository(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    db.delete(repo)  # CodeFile/Symbol rows cascade-delete via the FK's ondelete=CASCADE
    db.commit()


@router.get("/{repo_id}/files", response_model=list[CodeFileOut])
def list_files(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    return db.query(CodeFile).filter(CodeFile.repository_id == repo_id).order_by(CodeFile.path).all()


@router.get("/{repo_id}/files/content", response_model=CodeFileContentOut)
def get_file_content(repo_id: str, path: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    return _get_file_or_404(repo_id, path, db, user.organization_id)


@router.get("/{repo_id}/symbols", response_model=list[SymbolOut])
def list_symbols(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    rows = (
        db.query(Symbol, CodeFile.path)
        .join(CodeFile, Symbol.file_id == CodeFile.id)
        .filter(Symbol.repository_id == repo_id)
        .order_by(CodeFile.path, Symbol.line_number)
        .all()
    )
    out = []
    for symbol, path in rows:
        item = SymbolOut.model_validate(symbol)
        item.file_path = path
        out.append(item)
    return out


@router.get("/{repo_id}/stats", response_model=RepositoryStatsOut)
def repository_stats(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    repo = _get_repo_or_404(repo_id, db, user.organization_id)

    files = db.query(CodeFile).filter(CodeFile.repository_id == repo_id).all()
    language_breakdown: dict[str, int] = {}
    for f in files:
        lang = f.language or "Other"
        language_breakdown[lang] = language_breakdown.get(lang, 0) + 1

    largest = sorted(files, key=lambda f: f.lines_of_code, reverse=True)[:10]
    symbol_count = db.query(Symbol).filter(Symbol.repository_id == repo_id).count()

    return RepositoryStatsOut(
        repository_id=repo_id,
        file_count=len(files),
        total_lines=sum(f.lines_of_code for f in files),
        total_size_bytes=sum(f.size_bytes for f in files),
        language_breakdown=language_breakdown,
        symbol_count=symbol_count,
        largest_files=[{"path": f.path, "lines_of_code": f.lines_of_code} for f in largest],
    )


@router.get("/{repo_id}/health", response_model=RepositoryHealthOut)
def repository_health_dashboard(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Repository Health Dashboard: code metrics, largest/most-complex
    files, dependency density, circular dependencies, duplicate/unused/dead
    symbols, risk hotspots, and a composite quality score with
    recommendations — all derived at query time from data already indexed
    by sync (see app/services/repository_health.py)."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return repository_health.build_health_dashboard(db, repo_id)


def _get_repo_or_404(repo_id: str, db: Session, organization_id: str | None) -> Repository:
    """Fetches a repository by ID, scoped to the caller's organization.

    Every route below passes the authenticated user's organization_id here
    — a repository ID from another tenant must 404, exactly like it doesn't
    exist, rather than leaking that repo's code/health/predictions/diffs to
    a user outside its organization.
    """
    repo = db.query(Repository).filter(
        Repository.id == repo_id, Repository.organization_id == organization_id,
    ).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    return repo


def _get_file_or_404(repo_id: str, path: str, db: Session, organization_id: str | None) -> CodeFile:
    """Fetches an indexed file by repo_id+path, scoped to the caller's
    organization via a join on Repository — mirrors _get_repo_or_404, so a
    file path can't be enumerated/guessed against another tenant's repo
    even if the caller already knows a valid repository_id."""
    file = (
        db.query(CodeFile)
        .join(Repository, CodeFile.repository_id == Repository.id)
        .filter(
            CodeFile.repository_id == repo_id, CodeFile.path == path,
            Repository.organization_id == organization_id,
        )
        .first()
    )
    if not file:
        raise HTTPException(status_code=404, detail="File not found in indexed repository")
    return file


# --- Dependency graph -------------------------------------------------------

@router.get("/{repo_id}/dependencies", response_model=DependencyGraphOut)
def dependency_graph(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Visualization-ready dependency graph: nodes are indexed files, edges
    are resolved import relationships (unresolved imports — third-party
    packages, paths outside the index — are counted but not graphed as
    edges since they have no target node)."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    files = db.query(CodeFile).filter(CodeFile.repository_id == repo_id).all()
    edges_q = db.query(FileDependency).filter(FileDependency.repository_id == repo_id).all()

    nodes = [DependencyGraphNodeOut(id=f.id, path=f.path, language=f.language) for f in files]
    edges = [
        DependencyGraphEdgeOut(source=e.from_file_id, target=e.to_file_id, resolved=True, import_raw=e.import_raw)
        for e in edges_q if e.resolved and e.to_file_id
    ]
    unresolved_count = sum(1 for e in edges_q if not e.resolved)

    return DependencyGraphOut(repository_id=repo_id, nodes=nodes, edges=edges, unresolved_count=unresolved_count)


@router.get("/{repo_id}/files/dependencies", response_model=list[RelatedFileOut])
def file_dependencies(repo_id: str, path: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Files that a single indexed file directly depends on / is depended on by."""
    file = _get_file_or_404(repo_id, path, db, user.organization_id)
    return code_intelligence.related_files(db, repo_id, file)


# --- Call graph --------------------------------------------------------------

@router.get("/{repo_id}/calls/graph", response_model=CallGraphOut)
def call_graph(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Visualization-ready call graph: nodes are indexed symbols that
    participate in at least one call edge, edges are detected calls between
    them (see app/services/call_graph_builder.py for how conservatively
    these are resolved)."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    edges_q = db.query(CallEdge).filter(CallEdge.repository_id == repo_id).all()
    if not edges_q:
        return CallGraphOut(repository_id=repo_id, nodes=[], edges=[])

    symbol_ids = {e.caller_symbol_id for e in edges_q} | {e.callee_symbol_id for e in edges_q if e.callee_symbol_id}
    symbols = db.query(Symbol, CodeFile.path).join(CodeFile, Symbol.file_id == CodeFile.id).filter(
        Symbol.id.in_(symbol_ids)
    ).all()

    nodes = [CallGraphNodeOut(id=s.id, name=s.name, kind=s.kind, file_path=path) for s, path in symbols]
    edges = [
        CallGraphEdgeOut(source=e.caller_symbol_id, target=e.callee_symbol_id,
                          callee_name=e.callee_name, line_number=e.line_number)
        for e in edges_q if e.callee_symbol_id
    ]
    return CallGraphOut(repository_id=repo_id, nodes=nodes, edges=edges)


@router.get("/symbols/{symbol_id}/calls", response_model=CallGraphOut)
def symbol_call_neighborhood(symbol_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Immediate callers + callees of one symbol (a focused slice of the
    full call graph, useful for "what does this function touch")."""
    symbol = (
        db.query(Symbol)
        .join(Repository, Symbol.repository_id == Repository.id)
        .filter(Symbol.id == symbol_id, Repository.organization_id == user.organization_id)
        .first()
    )
    if not symbol:
        raise HTTPException(status_code=404, detail="Symbol not found")

    edges_q = db.query(CallEdge).filter(
        or_(CallEdge.caller_symbol_id == symbol_id, CallEdge.callee_symbol_id == symbol_id)
    ).all()
    symbol_ids = {symbol_id}
    for e in edges_q:
        symbol_ids.add(e.caller_symbol_id)
        if e.callee_symbol_id:
            symbol_ids.add(e.callee_symbol_id)

    symbols = db.query(Symbol, CodeFile.path).join(CodeFile, Symbol.file_id == CodeFile.id).filter(
        Symbol.id.in_(symbol_ids)
    ).all()
    nodes = [CallGraphNodeOut(id=s.id, name=s.name, kind=s.kind, file_path=path) for s, path in symbols]
    edges = [
        CallGraphEdgeOut(source=e.caller_symbol_id, target=e.callee_symbol_id,
                          callee_name=e.callee_name, line_number=e.line_number)
        for e in edges_q if e.callee_symbol_id
    ]
    return CallGraphOut(repository_id=symbol.repository_id, nodes=nodes, edges=edges)


# --- Repository Context Graph -------------------------------------------------

@router.get("/{repo_id}/graph/overview", response_model=ContextGraphOverviewOut)
def context_graph_overview(repo_id: str, max_nodes: int = Query(default=300, le=2000),
                            db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Unified graph over files, symbols, dependencies, and calls — bounded
    to `max_nodes` symbol nodes for a renderable viewer payload."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return context_graph.graph_overview(db, repo_id, max_nodes=max_nodes)


@router.get("/{repo_id}/graph/neighbors", response_model=ContextGraphNeighborsOut)
def context_graph_neighbors(repo_id: str, node_id: str = Query(..., description="e.g. 'file:CF-123' or 'symbol:SYM-45'"),
                             depth: int = Query(default=1, ge=1, le=5),
                             db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    _get_repo_or_404(repo_id, db, user.organization_id)
    try:
        return context_graph.graph_neighbors(db, repo_id, node_id, depth=depth)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/{repo_id}/graph/path", response_model=ContextGraphPathOut)
def context_graph_shortest_path(repo_id: str, from_node: str, to_node: str,
                                 db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Shortest path between two graph nodes. An empty, `found: false`
    result means the nodes are legitimately disconnected — not an error."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    try:
        return context_graph.shortest_path(db, repo_id, from_node, to_node)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/{repo_id}/graph/dependency-chain", response_model=DependencyChainOut)
def context_graph_dependency_chain(repo_id: str, path: str, max_depth: int = Query(default=10, ge=1, le=50),
                                    db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Transitive forward chain of what this file depends on."""
    file = _get_file_or_404(repo_id, path, db, user.organization_id)
    return context_graph.dependency_chain(db, repo_id, file.id, max_depth=max_depth)


@router.get("/{repo_id}/graph/impact", response_model=ImpactGraphOut)
def context_graph_impact(repo_id: str, path: str, max_depth: int = Query(default=10, ge=1, le=50),
                          db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Full node+edge blast-radius graph of what transitively depends on
    this file — the graph-shaped counterpart to /files/impacted."""
    file = _get_file_or_404(repo_id, path, db, user.organization_id)
    return context_graph.impact_graph(db, repo_id, file.id, max_depth=max_depth)


# --- File history & commit analysis ------------------------------------------

@router.get("/{repo_id}/files/history", response_model=list[FileCommitOut])
async def file_history(
    repo_id: str, path: str, refresh: bool = False,
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """Commit history for one indexed file — author, timestamp, message.
    Served from cache unless `refresh=true`, since GitHub's unauthenticated
    API is rate-limited to 60 req/hr."""
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    _get_file_or_404(repo_id, path, db, user.organization_id)

    cached = commit_history.get_cached_history(db, repo_id, path)
    if cached and not refresh:
        return cached

    try:
        return await commit_history.sync_file_history(db, repo, path)
    except github.GitHubError as exc:
        if cached:
            return cached  # serve stale cache rather than fail the request
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/{repo_id}/commits/sync")
async def sync_commit_history(
    repo_id: str, limit: int = Query(default=github.MAX_FILES_PER_COMMIT_SYNC, le=200),
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """Bulk-fetches commit history for this repository's files (bounded —
    see commit_history.bulk_sync_commit_history), feeding the hotspot and
    contributor views below."""
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    synced = await commit_history.bulk_sync_commit_history(db, repo, limit=limit)
    try:
        from app.services import workflow_engine
        workflow_engine.fire_event_triggers(db, repo, "commit", {"files_synced": synced})
    except Exception:  # noqa: BLE001 - a workflow trigger failure must never break commit sync
        logger.exception("commit workflow-trigger evaluation failed for repo %s", repo.id)
    return {"repository_id": repo_id, "files_synced": synced}


@router.get("/{repo_id}/commits/analysis", response_model=CommitAnalysisOut)
def commit_analysis(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Commit hotspots (most-frequently-modified files), recently changed
    files, and contributor stats — computed from cached commit history. Run
    POST /{repo_id}/commits/sync first if no history has been cached yet."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return CommitAnalysisOut(
        repository_id=repo_id,
        hotspots=commit_history.commit_hotspots(db, repo_id),
        recent_changes=commit_history.recently_changed(db, repo_id),
        contributors=commit_history.contributor_stats(db, repo_id),
    )


# --- AI code understanding ----------------------------------------------------

@router.get("/{repo_id}/files/summary", response_model=FileSummaryOut)
def file_summary(repo_id: str, path: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    file = _get_file_or_404(repo_id, path, db, user.organization_id)
    return code_intelligence.summarize_file(db, file)


@router.get("/{repo_id}/files/related", response_model=list[RelatedFileOut])
def files_related(repo_id: str, path: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    file = _get_file_or_404(repo_id, path, db, user.organization_id)
    return code_intelligence.related_files(db, repo_id, file)


@router.get("/{repo_id}/files/impacted", response_model=list[ImpactedFileOut])
def files_impacted(repo_id: str, path: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """What else might be affected by changing this file — reverse
    dependency traversal, up to 2 hops."""
    file = _get_file_or_404(repo_id, path, db, user.organization_id)
    return code_intelligence.impacted_files(db, repo_id, file)


@router.get("/{repo_id}/navigate", response_model=NavigateResultOut)
def navigate(repo_id: str, q: str = Query(..., min_length=1, max_length=300),
             db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Code navigation assistant — natural-language-ish queries like
    "where is X defined" or "what calls Y", resolved against indexed
    symbols/files/call graph. See app/services/code_intelligence.py."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return code_intelligence.navigate(db, repo_id, q)
