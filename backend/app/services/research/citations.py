"""Per-turn, server-verified citation registry.

Only pages actually fetched OK in THIS turn can be cited. Markers look like
[[cite:<turn_key>.<n>]]; anything else (unknown id, other turn, failed fetch,
bare URLs not matching a fetched page) is stripped/flagged before the answer is returned.
"""
from __future__ import annotations

import re
import secrets
import time
from dataclasses import dataclass, asdict
from typing import Optional
from urllib.parse import urlsplit

_MARK = re.compile(r"\[\[cite:([^\]\s]{1,64})\]\]")
_URL = re.compile(r"https?://[^\s<>\")\]]+", re.I)


@dataclass
class Citation:
    id: str
    turn_id: str
    requested_url: str
    final_url: str
    title: str
    domain: str
    published: Optional[str]
    retrieved_at: float
    excerpt: str
    fetch_status: str  # "ok" | "failed"


@dataclass
class VerifiedAnswer:
    text: str
    used: "list[Citation]"
    rejected_ids: "list[str]"
    unverified_urls: "list[str]"
    live_research_claimed_without_tools: bool = False


class CitationRegistry:
    def __init__(self, turn_id: str):
        self.turn_id = turn_id
        self._key = secrets.token_hex(3)
        self._items: "dict[str, Citation]" = {}
        self._by_url: "dict[str, str]" = {}

    def register_fetch(self, *, requested_url: str, final_url: str, title: str = "",
                       published: Optional[str] = None, excerpt: str = "", ok: bool = True) -> Optional[Citation]:
        """Failed fetches are recorded as failed and are never citable (returns None)."""
        if not ok:
            self._items[f"failed.{len(self._items)}"] = Citation(
                f"failed.{len(self._items)}", self.turn_id, requested_url[:2048], final_url[:2048], title[:300],
                urlsplit(final_url).hostname or "", published, time.time(), "", "failed")
            return None
        if final_url in self._by_url:                       # duplicate source -> same citation
            return self._items[self._by_url[final_url]]
        cid = f"{self._key}.{sum(1 for c in self._items.values() if c.fetch_status == 'ok') + 1}"
        c = Citation(cid, self.turn_id, requested_url[:2048], final_url[:2048], title[:300],
                     urlsplit(final_url).hostname or "", published, time.time(), excerpt[:400], "ok")
        self._items[cid] = c
        self._by_url[final_url] = cid
        return c

    def get(self, cid: str) -> Optional[Citation]:
        c = self._items.get(cid)
        return c if c and c.fetch_status == "ok" else None

    def verify_answer(self, text: str, *, search_tool_ran: bool = False) -> VerifiedAnswer:
        used: "dict[str, Citation]" = {}
        rejected: "list[str]" = []

        def sub(m):
            c = self.get(m.group(1))
            if c is None:
                rejected.append(m.group(1))
                return "[unverified source removed]"
            used.setdefault(c.id, c)
            return f"[{list(used).index(c.id) + 1}]"
        out = _MARK.sub(sub, text)
        allowed = {c.final_url.rstrip("/") for c in self._items.values() if c.fetch_status == "ok"}
        allowed |= {c.requested_url.rstrip("/") for c in self._items.values() if c.fetch_status == "ok"}
        bad = [u for u in _URL.findall(out) if u.rstrip("/.,;") not in allowed]
        for u in bad:
            out = out.replace(u, "[unverified link removed]")
        claimed = bool(re.search(r"(?i)\b(i (searched|browsed|looked up)|according to (my )?(live|web) search)\b", out))
        return VerifiedAnswer(out, list(used.values()), rejected, bad, claimed and not search_tool_ran)

    def public_sources(self, used: "list[Citation]") -> "list[dict]":
        d = []
        for i, c in enumerate(used, 1):
            row = asdict(c)
            row["number"] = i
            d.append(row)
        return d
