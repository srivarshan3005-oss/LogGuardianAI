"""Chunking, relevance ranking and context building over extracted text.

No embeddings or external services: a small BM25 keyword ranker is enough to
pick the relevant parts of large documents and costs nothing to run.
Everything placed in front of a model is wrapped in <attachment> tags and the
content is neutralised so it can't close the tag early (prompt-injection hygiene);
the system prompt additionally tells the model the content is data, not instructions.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

SECTION_RE = re.compile(r"^\u27e6(.{1,200}?)\u27e7$", re.M)
CHUNK_CHARS = 1800
CHUNK_LINES = 80
LINE_KINDS = {"text", "code", "csv"}
STOPWORDS = frozenset("""a an and are as at be but by for from has have how i if in is it its me my of on or our so that the their
them then there these they this to was we what when where which who why will with you your can could do does did about into than""".split())


@dataclass
class Chunk:
    attachment_id: str
    filename: str
    kind: str
    label: str            # "page 3" / "sheet Sales" / "file src/app.py" / ""
    start_line: int | None
    end_line: int | None
    text: str
    index: int            # position within the attachment (for reading order)
    head: bool = False


def tokens(text: str) -> list[str]:
    out: list[str] = []
    for w in re.findall(r"[A-Za-z0-9_]{2,}", text):
        low = w.lower()
        parts = [p for p in re.split(r"_+", low) if len(p) >= 2]
        camel = [p.lower() for p in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", w) if len(p) >= 2]
        for t in {low, *parts, *camel}:
            if t not in STOPWORDS:
                out.append(t)
    return out


def split_sections(text: str) -> list[tuple[str, str]]:
    """[(label, body)]; text before the first marker (plain files) gets label ''."""
    matches = list(SECTION_RE.finditer(text))
    if not matches:
        return [("", text)]
    out: list[tuple[str, str]] = []
    if text[: matches[0].start()].strip():
        out.append(("", text[: matches[0].start()]))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out.append((m.group(1), text[m.end():end].strip("\n")))
    return out


def chunk_attachment(att) -> list[Chunk]:
    chunks: list[Chunk] = []
    show_lines_default = att.kind in LINE_KINDS
    for label, body in split_sections(att.extracted_text or ""):
        show_lines = show_lines_default or label.startswith("file ")
        lines = body.split("\n")
        buf: list[str] = []
        size, start = 0, 1
        for n, line in enumerate(lines, start=1):
            pieces = [line[i:i + CHUNK_CHARS] for i in range(0, len(line), CHUNK_CHARS)] or [""]
            for piece in pieces:
                if buf and (size + len(piece) > CHUNK_CHARS or len(buf) >= CHUNK_LINES):
                    chunks.append(Chunk(att.id, att.filename, att.kind, label, start if show_lines else None,
                                        (n - 1) if show_lines else None, "\n".join(buf), len(chunks)))
                    buf, size, start = [], 0, n
                buf.append(piece)
                size += len(piece) + 1
        if any(b.strip() for b in buf):
            chunks.append(Chunk(att.id, att.filename, att.kind, label, start if show_lines else None,
                                len(lines) if show_lines else None, "\n".join(buf), len(chunks)))
    if chunks:
        chunks[0].head = True
    return chunks


def _bm25_scores(chunks: list[Chunk], query: str, boost_ids: set[str]) -> list[float]:
    q = set(tokens(query))
    if not q or not chunks:
        return [0.0] * len(chunks)
    docs = [Counter(tokens(c.text + " " + c.filename + " " + c.label)) for c in chunks]
    lens = [sum(d.values()) or 1 for d in docs]
    avg = sum(lens) / len(lens)
    df = Counter(t for d in docs for t in d if t in q)
    n = len(chunks)
    scores = []
    for c, d, ln in zip(chunks, docs, lens):
        s = 0.0
        for t in q:
            f = d.get(t, 0)
            if f:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                s += idf * (f * 2.5) / (f + 1.5 * (0.25 + 0.75 * ln / avg))
        if c.attachment_id in boost_ids:
            s *= 1.5
        scores.append(s)
    return scores


_EMBEDDER = None
_EMBEDDER_PATH = None


def _semantic_scores(chunks: list[Chunk], query: str) -> list[float] | None:
    """Optional local-only embeddings. No model download or external API is attempted."""
    global _EMBEDDER, _EMBEDDER_PATH
    try:
        from app.config import settings
        model_path = settings.local_embedding_model_path
        if not model_path:
            return None
        if _EMBEDDER is None or _EMBEDDER_PATH != model_path:
            from sentence_transformers import SentenceTransformer
            _EMBEDDER = SentenceTransformer(model_path, local_files_only=True)
            _EMBEDDER_PATH = model_path
        vectors = _EMBEDDER.encode([query] + [c.text[:5000] for c in chunks], normalize_embeddings=True,
                                   convert_to_numpy=True, show_progress_bar=False)
        return [float(v) for v in (vectors[1:] @ vectors[0])]
    except (ImportError, OSError, ValueError, RuntimeError):
        return None


def _hybrid_scores(chunks: list[Chunk], query: str, boost_ids: set[str] | None = None) -> tuple[list[float], str]:
    lexical = _bm25_scores(chunks, query, boost_ids or set())
    semantic = _semantic_scores(chunks, query)
    if semantic is None:
        return lexical, "bm25"
    from app.config import settings
    threshold = max(-1.0, min(0.99, float(settings.local_embedding_similarity_threshold)))
    max_lex = max(lexical, default=0.0) or 1.0
    # Blend normalized lexical and thresholded cosine similarity; weak semantic matches are discarded.
    scores = [0.55 * (lex / max_lex) + 0.45 * (max(0.0, (sem - threshold) / (1.0 - threshold)) if sem >= threshold else 0.0)
              for lex, sem in zip(lexical, semantic)]
    return scores, "hybrid_bm25_local_embedding"


def _neutralise(text: str) -> str:
    return re.sub(r"</\s*attachment", "<\\/attachment", text, flags=re.I)


def _attr(value: str) -> str:
    return re.sub(r'["<>\r\n]', "'", value)[:200]


def render_chunk(c: Chunk, number_lines: bool) -> str:
    where = c.label
    if c.start_line is not None:
        rng = f"lines {c.start_line}-{c.end_line}"
        where = f"{where}, {rng}" if where else rng
    body = c.text
    if number_lines and c.start_line is not None:
        body = "\n".join(f"{i:>5}| {ln}" for i, ln in enumerate(body.split("\n"), start=c.start_line))
    return (f"[{where}]\n" if where else "") + _neutralise(body)


def build_context(attachments: list, query: str, budget_chars: int, priority_ids: set[str] | None = None) -> tuple[str, dict]:
    """Returns (context_text, stats). Empty string when there is nothing to show."""
    priority_ids = priority_ids or set()
    by_att = {a.id: a for a in attachments}
    all_chunks: list[Chunk] = []
    for a in attachments:
        all_chunks.extend(chunk_attachment(a))
    total_chars = sum(len(c.text) for c in all_chunks)
    if not all_chunks:
        return "", {"attachments": 0, "chunks_included": 0, "chunks_total": 0, "chars": 0, "truncated": False}

    if total_chars <= budget_chars:
        chosen = list(all_chunks)
    else:
        chosen_set: set[tuple[str, int]] = set()
        used = 0

        def take(c: Chunk) -> None:
            nonlocal used
            key = (c.attachment_id, c.index)
            if key not in chosen_set and used + len(c.text) <= budget_chars:
                chosen_set.add(key)
                used += len(c.text)

        per_att_head = max(1500, budget_chars // (4 * len(attachments)))
        for a in attachments:   # every file gets its opening so the model knows what it is
            head_used = 0
            for c in (x for x in all_chunks if x.attachment_id == a.id):
                if head_used >= per_att_head:
                    break
                take(c)
                head_used += len(c.text)
        scores, _retrieval_mode = _hybrid_scores(all_chunks, query, priority_ids)
        for c, s in sorted(zip(all_chunks, scores), key=lambda p: -p[1]):
            if s <= 0:
                break
            take(c)
        chosen = [c for c in all_chunks if (c.attachment_id, c.index) in chosen_set]

    blocks, order = [], []
    for c in chosen:
        if c.attachment_id not in order:
            order.append(c.attachment_id)
    for aid in order:
        a = by_att[aid]
        parts = [render_chunk(c, True) for c in chosen if c.attachment_id == aid]
        blocks.append(f'<attachment id="{_attr(a.id)}" name="{_attr(a.filename)}" kind="{a.kind}">\n' + "\n\n".join(parts) + "\n</attachment>")
    truncated = len(chosen) < len(all_chunks)
    if truncated:
        blocks.append(f"[Only {len(chosen)} of {len(all_chunks)} sections of the attached files are shown, chosen for relevance to the question. "
                      "The rest was left out; say so if the answer may depend on it.]")
    stats = {"attachments": len(order), "chunks_included": len(chosen), "chunks_total": len(all_chunks),
             "chars": sum(len(c.text) for c in chosen), "truncated": truncated}
    return "\n\n".join(blocks), stats


def search_attachment(att, query: str, limit: int = 8) -> list[dict]:
    chunks = chunk_attachment(att)
    scores, retrieval_mode = _hybrid_scores(chunks, query)
    ranked = [(c, s) for c, s in sorted(zip(chunks, scores), key=lambda p: -p[1]) if s > 0][:limit]
    out = []
    for c, s in ranked:
        snippet = " ".join(c.text.split())
        low = snippet.lower()
        q_tokens = [t for t in set(tokens(query)) if t in low]
        pos = min((low.find(t) for t in q_tokens), default=0)
        start = max(0, pos - 80)
        out.append({"label": c.label or None, "start_line": c.start_line, "end_line": c.end_line,
                    "snippet": ("…" if start else "") + snippet[start:start + 300] + ("…" if len(snippet) > start + 300 else ""),
                    "score": round(s, 3), "retrieval_mode": retrieval_mode,
                    "source": att.filename})
    return out
