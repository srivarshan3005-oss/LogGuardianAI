"""Per-turn tool-loop budgets, duplicate-call and repeated-call detection."""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass(frozen=True)
class LoopLimits:
    max_steps: int = 6
    max_seconds: float = 90.0
    max_total_result_chars: int = 60_000
    max_pages: int = 5
    max_tokens: int = 60_000
    max_same_tool_calls: int = 4


class Verdict:
    OK, DUPLICATE, STOP = "ok", "duplicate", "stop"


class ToolLoopGuard:
    def __init__(self, limits: LoopLimits = LoopLimits(), clock: Callable[[], float] = time.monotonic):
        self.limits, self._clock, self._t0 = limits, clock, clock()
        self.steps = self.pages = self.tokens = self.result_chars = 0
        self._seen: "dict[str, str]" = {}      # call signature -> cached result ref
        self._per_tool: "dict[str, int]" = {}
        self.stop_reason: Optional[str] = None

    @staticmethod
    def signature(name: str, args: dict) -> str:
        return hashlib.sha256((name + json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)).encode()).hexdigest()

    def check(self, name: str, args: dict, *, is_page_read: bool = False) -> "tuple[str, Optional[str]]":
        """Returns (verdict, cached_result_ref_or_reason). STOP is sticky."""
        if self.stop_reason:
            return Verdict.STOP, self.stop_reason
        if self._clock() - self._t0 > self.limits.max_seconds:
            return self._stop("wall_clock_limit")
        if self.tokens > self.limits.max_tokens:
            return self._stop("token_budget")
        if self.result_chars > self.limits.max_total_result_chars:
            return self._stop("result_size_budget")
        sig = self.signature(name, args)
        if sig in self._seen:
            return Verdict.DUPLICATE, self._seen[sig]       # never re-executed
        if self.steps >= self.limits.max_steps:
            return self._stop("max_steps")
        if self._per_tool.get(name, 0) >= self.limits.max_same_tool_calls:
            return self._stop("repeated_tool_loop")
        if is_page_read and self.pages >= self.limits.max_pages:
            return self._stop("max_pages")
        return Verdict.OK, None

    def record(self, name: str, args: dict, result_ref: str, *, result_chars: int = 0,
               tokens: int = 0, is_page_read: bool = False) -> None:
        self.steps += 1
        self.pages += 1 if is_page_read else 0
        self.tokens += tokens
        self.result_chars += result_chars
        self._per_tool[name] = self._per_tool.get(name, 0) + 1
        self._seen[self.signature(name, args)] = result_ref

    def _stop(self, reason: str):
        self.stop_reason = reason
        return Verdict.STOP, reason
