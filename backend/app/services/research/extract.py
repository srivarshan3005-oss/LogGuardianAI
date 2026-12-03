"""Readable-text extraction (stdlib html.parser; no new dependency).

Output is plain text only: scripts, styles, hidden elements, comments, forms,
iframes and markup are dropped. Raw HTML is never returned.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Optional

_SKIP = {"script", "style", "noscript", "template", "iframe", "object", "embed", "svg", "canvas",
         "form", "select", "option", "button", "input", "textarea", "nav", "footer", "aside", "head"}
_VOID = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}
_BLOCK = {"p", "div", "section", "article", "main", "li", "ul", "ol", "tr", "table", "h1", "h2", "h3",
          "h4", "h5", "h6", "blockquote", "pre", "br", "hr", "dd", "dt", "dl"}
_HIDDEN = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0\b|opacity\s*:\s*0(\.0+)?\s*(;|$)", re.I)
_DATE_META = ("article:published_time", "og:article:published_time", "datePublished", "date",
              "pubdate", "publishdate", "dc.date", "dc.date.issued", "parsely-pub-date")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?)?")


@dataclass
class Extracted:
    title: str
    text: str
    published: Optional[str]
    truncated: bool


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: "list[str]" = []
        self.title = ""
        self.published: Optional[str] = None
        self._stack: "list[tuple[str, bool]]" = []   # (tag, hidden)
        self._in_title = False

    @property
    def _hidden(self) -> bool:
        return any(h for _, h in self._stack)

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            key = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if key in {k.lower() for k in _DATE_META} and not self.published and _ISO.match(a.get("content", "").strip()):
                self.published = a["content"].strip()[:40]
            return
        if tag == "title":
            self._in_title = True
        if tag == "time" and not self.published and _ISO.match(a.get("datetime", "").strip()):
            self.published = a["datetime"].strip()[:40]
        if tag in _VOID:
            if tag in _BLOCK:
                self.parts.append("\n")
            return
        hidden = (tag in _SKIP or "hidden" in a or a.get("aria-hidden", "").lower() == "true"
                  or bool(_HIDDEN.search(a.get("style", ""))))
        self._stack.append((tag, hidden))
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._hidden:
            self.parts.append(data)

    def handle_comment(self, data):  # comments are never emitted
        pass


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = "".join(c for c in text if c in "\n\t" or (unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn")))
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def extract_readable(body: bytes, content_type: str, charset: str = "utf-8", *, max_chars: int = 20_000) -> Extracted:
    try:
        html = body.decode(charset, "replace")
    except LookupError:
        html = body.decode("utf-8", "replace")
    if content_type == "text/plain":
        text = _clean(html)
        return Extracted("", text[:max_chars], None, len(text) > max_chars)
    p = _Parser()
    try:
        p.feed(html)
        p.close()
    except Exception:  # malformed markup must never crash the tool
        pass
    text = _clean("".join(p.parts))
    return Extracted(_clean(p.title)[:300], text[:max_chars], p.published, len(text) > max_chars)
