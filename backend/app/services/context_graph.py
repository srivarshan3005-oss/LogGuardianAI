"""
Repository Context Graph: a read-only query layer over the tables Phase 2
already builds (CodeFile, Symbol, FileDependency, CallEdge, FileCommit) —
no new tables, no new build step. It answers graph-shaped questions
("what's near this node", "how do these two connect", "what would this
change ripple into") by combining the dependency graph (file-level) and
call graph (symbol-level) that are already maintained by
dependency_graph_builder.py / call_graph_builder.py during sync.

Node ids are namespaced as "file:<CodeFile.id>" or "symbol:<Symbol.id>" so
a single graph can mix both node types without collision.
"""
from __future__ import annotations

from collections import deque

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import CallEdge, CodeFile, FileCommit, FileDependency, Symbol


def _file_node(f: CodeFile) -> dict:
    return {"id": f"file:{f.id}", "type": "file", "label": f.path, "language": f.language}


def _symbol_node(s: Symbol, file_path: str) -> dict:
    return {"id": f"symbol:{s.id}", "type": "symbol", "label": s.name, "kind": s.kind, "file_path": file_path}


def graph_overview(db: Session, repository_id: str, max_nodes: int = 300) -> dict:
    """A bounded snapshot of the whole context graph: file nodes, symbol
    nodes (capped), dependency edges, call edges, and commit counts per
    file for sizing/coloring in the UI."""
    files = db.query(CodeFile).filter(CodeFile.repository_id == repository_id).all()
    files_by_id = {f.id: f for f in files}

    symbols = (
        db.query(Symbol).filter(Symbol.repository_id == repository_id)
        .order_by(Symbol.line_number).limit(max_nodes).all()
    )

    dep_edges = db.query(FileDependency).filter(
        FileDependency.repository_id == repository_id, FileDependency.resolved.is_(True)
    ).all()
    call_edges = db.query(CallEdge).filter(
        CallEdge.repository_id == repository_id, CallEdge.callee_symbol_id.isnot(None)
    ).all()

    commit_counts: dict[str, int] = {}
    for path, count in (
        db.query(FileCommit.path, func.count(FileCommit.id))
        .filter(FileCommit.repository_id == repository_id)
        .group_by(FileCommit.path).all()
    ):
        commit_counts[path] = count

    nodes = [
        {**_file_node(f), "commit_count": commit_counts.get(f.path, 0)}
        for f in files
    ] + [
        _symbol_node(s, files_by_id[s.file_id].path) for s in symbols if s.file_id in files_by_id
    ]

    edges = [
        {"source": f"file:{e.from_file_id}", "target": f"file:{e.to_file_id}", "type": "depends_on"}
        for e in dep_edges
    ] + [
        {"source": f"symbol:{e.caller_symbol_id}", "target": f"symbol:{e.callee_symbol_id}", "type": "calls"}
        for e in call_edges
    ]

    return {
        "repository_id": repository_id,
        "nodes": nodes,
        "edges": edges,
        "file_count": len(files),
        "symbol_count": db.query(Symbol).filter(Symbol.repository_id == repository_id).count(),
        "truncated": len(symbols) >= max_nodes,
    }


def _parse_node_id(node_id: str) -> tuple[str, str]:
    kind, _, raw_id = node_id.partition(":")
    if kind not in ("file", "symbol") or not raw_id:
        raise ValueError(f"Invalid node id: {node_id!r} (expected 'file:<id>' or 'symbol:<id>')")
    return kind, raw_id


def _adjacency(db: Session, repository_id: str) -> dict[str, set[str]]:
    """Undirected adjacency across both the dependency graph and the call
    graph, used for neighbor lookups and shortest-path search."""
    adjacency: dict[str, set[str]] = {}

    def link(a: str, b: str) -> None:
        adjacency.setdefault(a, set()).add(b)
        adjacency.setdefault(b, set()).add(a)

    for e in db.query(FileDependency).filter(
        FileDependency.repository_id == repository_id, FileDependency.resolved.is_(True)
    ).all():
        link(f"file:{e.from_file_id}", f"file:{e.to_file_id}")

    for e in db.query(CallEdge).filter(
        CallEdge.repository_id == repository_id, CallEdge.callee_symbol_id.isnot(None)
    ).all():
        link(f"symbol:{e.caller_symbol_id}", f"symbol:{e.callee_symbol_id}")
        # Bridge a symbol to its containing file so cross-node-type paths
        # (e.g. "how does this function relate to that file") resolve.
        link(f"symbol:{e.caller_symbol_id}", f"file:{e.file_id}")
        if e.callee_symbol_id:
            callee_file = db.query(Symbol.file_id).filter(Symbol.id == e.callee_symbol_id).scalar()
            if callee_file:
                link(f"symbol:{e.callee_symbol_id}", f"file:{callee_file}")

    return adjacency


def _describe_node(db: Session, node_id: str) -> dict | None:
    kind, raw_id = _parse_node_id(node_id)
    if kind == "file":
        f = db.query(CodeFile).filter(CodeFile.id == raw_id).first()
        return _file_node(f) if f else None
    s = db.query(Symbol).filter(Symbol.id == raw_id).first()
    if not s:
        return None
    f = db.query(CodeFile).filter(CodeFile.id == s.file_id).first()
    return _symbol_node(s, f.path if f else "")


def graph_neighbors(db: Session, repository_id: str, node_id: str, depth: int = 1) -> dict:
    """BFS neighborhood of one node, up to `depth` hops, across both the
    dependency and call graphs."""
    adjacency = _adjacency(db, repository_id)
    if node_id not in adjacency:
        return {"node": _describe_node(db, node_id), "neighbors": []}

    visited = {node_id: 0}
    queue = deque([node_id])
    while queue:
        current = queue.popleft()
        if visited[current] >= depth:
            continue
        for neighbor in adjacency.get(current, ()):
            if neighbor not in visited:
                visited[neighbor] = visited[current] + 1
                queue.append(neighbor)

    neighbors = []
    for other_id, hops in visited.items():
        if other_id == node_id:
            continue
        described = _describe_node(db, other_id)
        if described:
            neighbors.append({**described, "hops": hops})
    neighbors.sort(key=lambda n: n["hops"])
    return {"node": _describe_node(db, node_id), "neighbors": neighbors}


def shortest_path(db: Session, repository_id: str, from_node: str, to_node: str) -> dict:
    """BFS shortest path between two nodes across the combined graph.
    Returns an empty path (not an error) when no connection exists —
    disconnected nodes are a legitimate, common answer here."""
    adjacency = _adjacency(db, repository_id)
    if from_node == to_node:
        node = _describe_node(db, from_node)
        return {"path": [node] if node else [], "found": bool(node)}
    if from_node not in adjacency or to_node not in adjacency:
        return {"path": [], "found": False}

    parents = {from_node: None}
    queue = deque([from_node])
    while queue:
        current = queue.popleft()
        if current == to_node:
            break
        for neighbor in adjacency.get(current, ()):
            if neighbor not in parents:
                parents[neighbor] = current
                queue.append(neighbor)

    if to_node not in parents:
        return {"path": [], "found": False}

    chain = []
    node = to_node
    while node is not None:
        chain.append(node)
        node = parents[node]
    chain.reverse()
    return {"path": [_describe_node(db, n) for n in chain], "found": True}


def dependency_chain(db: Session, repository_id: str, file_id: str, max_depth: int = 10) -> dict:
    """Directed forward walk of what `file_id` (transitively) depends on,
    hop by hop — i.e. the chain of imports, not just direct ones."""
    visited: dict[str, int] = {file_id: 0}
    frontier = [file_id]
    depth = 0
    while frontier and depth < max_depth:
        depth += 1
        edges = db.query(FileDependency).filter(
            FileDependency.repository_id == repository_id,
            FileDependency.from_file_id.in_(frontier),
            FileDependency.resolved.is_(True),
        ).all()
        next_frontier = []
        for e in edges:
            if e.to_file_id and e.to_file_id not in visited:
                visited[e.to_file_id] = depth
                next_frontier.append(e.to_file_id)
        frontier = next_frontier

    files = db.query(CodeFile).filter(CodeFile.id.in_(visited.keys())).all()
    chain = [{"file_id": f.id, "path": f.path, "depth": visited[f.id]} for f in files]
    chain.sort(key=lambda c: c["depth"])
    return {"file_id": file_id, "chain": chain, "max_depth_reached": depth >= max_depth}


def impact_graph(db: Session, repository_id: str, file_id: str, max_depth: int = 10) -> dict:
    """Directed reverse walk of what (transitively) depends on `file_id` —
    the blast radius if it changes. Same traversal direction as
    code_intelligence.impacted_files, exposed here as a full graph
    (nodes+edges) rather than a flat ranked list, for the graph viewer."""
    visited: dict[str, int] = {file_id: 0}
    edges_out: list[dict] = []
    frontier = [file_id]
    depth = 0
    while frontier and depth < max_depth:
        depth += 1
        edges = db.query(FileDependency).filter(
            FileDependency.repository_id == repository_id, FileDependency.to_file_id.in_(frontier)
        ).all()
        next_frontier = []
        for e in edges:
            edges_out.append({"source": e.from_file_id, "target": e.to_file_id})
            if e.from_file_id not in visited:
                visited[e.from_file_id] = depth
                next_frontier.append(e.from_file_id)
        frontier = next_frontier

    files = db.query(CodeFile).filter(CodeFile.id.in_(visited.keys())).all()
    nodes = [{"file_id": f.id, "path": f.path, "depth": visited[f.id]} for f in files]
    nodes.sort(key=lambda n: n["depth"])
    return {"file_id": file_id, "nodes": nodes, "edges": edges_out, "max_depth_reached": depth >= max_depth}
