"""Long-conversation management.

Strategy (deliberately simple and honest): keep the most recent messages that fit
a token budget and drop the oldest. Tokens are ESTIMATED as chars/4 — real
tokenizers differ per model, so the budget is a safety margin, not an exact fit.
Summarising dropped history is NOT implemented in Milestone 1."""
from __future__ import annotations

from app.ai.chat.schema import ChatMessage


class MessageTooLongError(ValueError):
    pass


IMAGE_TOKEN_ESTIMATE = 1500   # rough per-image cost; real cost varies by provider and image size


def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


def message_tokens(m: ChatMessage) -> int:
    return estimate_tokens(m.content) + IMAGE_TOKEN_ESTIMATE * len(m.images)


def trim_history(messages: list[ChatMessage], budget_tokens: int, reserved_tokens: int = 0) -> tuple[list[ChatMessage], int]:
    """Returns (kept_messages, dropped_count). The newest message is always kept
    (MessageTooLongError if it alone exceeds the budget). The kept window always
    starts with a user turn."""
    if not messages:
        return [], 0
    available = budget_tokens - reserved_tokens
    last_cost = message_tokens(messages[-1])
    if last_cost > available:
        raise MessageTooLongError("The latest message (including any attached file text and images) is too long for the model's context budget. Try attaching fewer or smaller files.")
    kept = [messages[-1]]
    used = last_cost
    for m in reversed(messages[:-1]):
        cost = message_tokens(m)
        if used + cost > available:
            break
        kept.append(m)
        used += cost
    kept.reverse()
    while len(kept) > 1 and kept[0].role != "user":
        kept.pop(0)
    return kept, len(messages) - len(kept)
