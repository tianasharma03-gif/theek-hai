"""Edges between the voice loop and the rest of the app."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Protocol
from .models import Family, Heard, NoteKind, PlanItem, StripOutcome


@dataclass
class CallContext:
    family: Family
    slot: str
    due: list[PlanItem]                                  # medicines to ask about now
    other_items: list[PlanItem] = field(default_factory=list)   # meals, activities, topics
    done_requests: list[str] = field(default_factory=list)      # tell her these are done
    recent_facts: list[str] = field(default_factory=list)       # short facts from past calls
    attempt: int = 1


class CallOutput(Protocol):
    async def audio(self, pcm24k: bytes) -> None: ...
    async def send(self, message: dict) -> None: ...     # WebSocket text messages from docs/plan.md


class CallHooks(Protocol):
    """Implemented by the service. Code behind these decides; the model only proposes."""
    async def record_live_dose(self, item_id: str, status: Heard, quote: str) -> None: ...
    async def add_note(self, kind: NoteKind, text: str, quote: str, private: bool) -> None: ...
    async def raise_urgent(self, text: str, quote: str) -> None: ...
    async def caption(self, id: str, who: str, text: str, final: bool) -> None: ...
        # sends the caption message, saves final ones, adds English, checks urgent words
    async def show_strip(self) -> None: ...
    def next_strip_outcome(self) -> StripOutcome | None: ...   # pops a result waiting to be spoken
