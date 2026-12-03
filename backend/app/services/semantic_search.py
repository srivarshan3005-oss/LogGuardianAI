"""
Semantic Code Search (Phase 2 cont.). There is no vector database or
external embedding API in this deployment, so "semantic" here means a
hashed bag-of-words vector (the hashing trick, dimension _VECTOR_DIM) with
cosine similarity — it captures term co-occurrence/overlap well enough to
surface conceptually related files for natural-language queries (e.g.
"where do we validate passwords" matching a file full of password/validate/
strength terms even without an exact substring match), but it is NOT a
transformer embedding and won't capture deep semantic meaning. Documented
trade-off, consistent with the rest of this codebase's approach to "real,
useful, honestly-scoped" features rather than simulated infrastructure.

Ranking is hybrid: cosine similarity (semantic) + a lexical bonus for exact
substring matches, so literal keyword search still works well within the
same endpoint.
"""
from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import CodeEmbedding, CodeFile

_VECTOR_DIM = 512
_TOKEN_RE = re.compile(r"[A-Za-z]+")


def _split_identifier(token: str) -> list[str]:
    """Splits camelCase/PascalCase/snake_case identifiers into lowercase parts."""
    token = token.replace("_", " ")
    token = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", token)
    return [t.lower() for t in token.split() if t]


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(text or ""):
        if len(raw) < 2:
            continue
        tokens.extend(_split_identifier(raw))
    return tokens


def _bucket(term: str) -> int:
    digest = hashlib.md5(term.encode("utf-8")).hexdigest()
    return int(digest, 16) % _VECTOR_DIM


def build_vector(text: str) -> tuple[dict, float]:
    """Returns (sparse hashed term-frequency vector, L2 norm)."""
    counts: dict[int, int] = {}
    for term in tokenize(text):
        b = _bucket(term)
        counts[b] = counts.get(b, 0) + 1
    if not counts:
        return {}, 0.0
    # log-scaled term frequency dampens very repetitive files (e.g. generated code)
    vector = {str(b): 1.0 + math.log(c) for b, c in counts.items()}
    norm = math.sqrt(sum(w * w for w in vector.values()))
    return vector, norm


def cosine_similarity(vec_a: dict, norm_a: float, vec_b: dict, norm_b: float) -> float:
    if not vec_a or not vec_b or norm_a == 0 or norm_b == 0:
        return 0.0
    # iterate the smaller dict for speed
    small, large = (vec_a, vec_b) if len(vec_a) <= len(vec_b) else (vec_b, vec_a)
    dot = sum(w * large.get(k, 0.0) for k, w in small.items())
    return dot / (norm_a * norm_b)


def ensure_embeddings(db: Session, repository_id: str) -> int:
    """Computes/refreshes embeddings for any indexed file in the repository
    that's missing one or has been re-indexed since its embedding was last
    computed. Returns the number of embeddings (re)computed."""
    files = db.query(CodeFile).filter(
        CodeFile.repository_id == repository_id, CodeFile.content.isnot(None)
    ).all()
    existing = {
        e.file_id: e for e in db.query(CodeEmbedding).filter(CodeEmbedding.repository_id == repository_id).all()
    }

    computed = 0
    for f in files:
        current = existing.get(f.id)
        if current and current.updated_at and f.indexed_at and current.updated_at >= f.indexed_at:
            continue
        text = f"{f.path}\n{f.content[:20000]}"  # bound very large files
        vector, norm = build_vector(text)
        if current:
            current.vector = vector
            current.norm = norm
            current.updated_at = datetime.utcnow()
            db.add(current)
        else:
            db.add(CodeEmbedding(file_id=f.id, repository_id=repository_id, vector=vector,
                                  norm=norm, updated_at=datetime.utcnow()))
        computed += 1
    if computed:
        db.commit()
    return computed


def semantic_search(db: Session, repository_ids: list[str], query: str, limit: int = 20) -> list[dict]:
    """Hybrid lexical + semantic ranked search across the given repositories'
    indexed files. Returns [{file_id, repository_id, path, language, score,
    snippet}], highest score first."""
    if not repository_ids or not query.strip():
        return []

    for repo_id in repository_ids:
        ensure_embeddings(db, repo_id)

    query_vector, query_norm = build_vector(query)
    q_lower = query.lower()

    files = db.query(CodeFile).filter(
        CodeFile.repository_id.in_(repository_ids), CodeFile.content.isnot(None)
    ).all()
    embeddings = {
        e.file_id: e for e in db.query(CodeEmbedding).filter(CodeEmbedding.repository_id.in_(repository_ids)).all()
    }

    scored = []
    for f in files:
        emb = embeddings.get(f.id)
        semantic_score = cosine_similarity(query_vector, query_norm, emb.vector, emb.norm) if emb else 0.0

        lexical_score = 0.0
        snippet = ""
        content_lower = f.content.lower()
        if q_lower in f.path.lower():
            lexical_score += 0.4
        if q_lower in content_lower:
            lexical_score += 0.4
            idx = content_lower.index(q_lower)
            line_start = content_lower.rfind("\n", 0, idx) + 1
            line_end = content_lower.find("\n", idx)
            if line_end == -1:
                line_end = len(f.content)
            snippet = f.content[line_start:line_end].strip()[:300]

        score = round(0.65 * semantic_score + 0.35 * lexical_score, 4)
        if score <= 0:
            continue
        if not snippet:
            snippet = f.content.strip().splitlines()[0][:300] if f.content.strip() else ""
        scored.append({
            "file_id": f.id, "repository_id": f.repository_id, "path": f.path,
            "language": f.language, "score": score, "snippet": snippet,
        })

    scored.sort(key=lambda r: r["score"], reverse=True)
    return scored[:limit]
