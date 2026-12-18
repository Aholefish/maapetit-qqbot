"""会话上下文：支持「详情」展开与 5 分钟内的追问承接（FR-2.6 / FR-1.1 除外）。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class Turn:
    intent: str
    text: str
    full_text: str
    at: float
    route_text: str = ""
    pending_stop: bool = False


@dataclass
class ConversationContext:
    turns: list[Turn] = field(default_factory=list)

    def last(self) -> Turn | None:
        return self.turns[-1] if self.turns else None


class ContextStore:
    def __init__(self, ttl_seconds: int = 300) -> None:
        self.ttl = ttl_seconds
        self._data: dict[str, ConversationContext] = {}

    def get(self, conv_id: str) -> ConversationContext:
        ctx = self._data.setdefault(conv_id, ConversationContext())
        now = time.monotonic()
        ctx.turns = [t for t in ctx.turns if now - t.at <= self.ttl]
        return ctx

    def remember(self, conv_id: str, turn: Turn) -> None:
        ctx = self.get(conv_id)
        ctx.turns.append(turn)
        if len(ctx.turns) > 8:
            ctx.turns = ctx.turns[-8:]

    def pending_stop(self, conv_id: str) -> bool:
        turn = self.get(conv_id).last()
        return bool(turn and turn.pending_stop and time.monotonic() - turn.at <= 60)

    def mark_pending_stop(self, conv_id: str, route_text: str) -> None:
        ctx = self.get(conv_id)
        if ctx.turns:
            ctx.turns[-1].pending_stop = True
            ctx.turns[-1].route_text = route_text
