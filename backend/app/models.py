"""Shared contract. Every other module and the web app use exactly these shapes."""
from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, Field

ItemKind = Literal["medicine", "meal", "activity", "topic"]
Heard = Literal["taken", "missed", "later", "unsure"]          # what one listener concluded
DoseStatus = Literal["checking", "taken", "missed", "later", "unsure"]
StripResult = Literal["matches", "different", "not_sure"]
NoteKind = Literal["request", "happy", "feeling", "food", "sleep", "health", "low_medicine", "plan", "urgent"]
CallState = Literal["ringing", "live", "checking", "done", "no_answer"]


class PlanItem(BaseModel):
    id: str = ""
    kind: ItemKind
    name: str                      # brand only for medicines: "Telma"
    strength: str = ""             # "40", "500", "60000"; number only, no unit
    suffix: str = ""               # "H", "AM", "SR"; empty when none
    purpose: str = ""              # "BP", "sugar"
    time: str | None = None        # "HH:MM", 24-hour, India time
    note: str = ""                 # "after breakfast", "ask about her knee"


class Plan(BaseModel):
    items: list[PlanItem] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)   # filled by rules.missing_questions


class StripRead(BaseModel):
    """One independent reading of one photo. The reader is never told the plan."""
    readable: bool = False
    brand: str = ""
    strength: str = ""
    suffix: str = ""


class StripOutcome(BaseModel):
    result: StripResult
    item_id: str | None = None
    say: str                       # fixed Hinglish line spoken and shown to Amma
    english: str


class HeardDose(BaseModel):
    item_id: str
    status: Heard
    quote: str = ""


class HeardNote(BaseModel):
    kind: NoteKind
    text: str                      # short English note for the child
    quote: str = ""                # her own words
    private: bool = False          # she asked not to share it


class SecondListen(BaseModel):
    """Separate model listening to the saved audio after the call."""
    doses: list[HeardDose] = Field(default_factory=list)
    notes: list[HeardNote] = Field(default_factory=list)


class Dose(BaseModel):
    item_id: str
    name: str                      # "Telma 40"
    time: str | None = None
    live: Heard | None = None
    second: Heard | None = None
    status: DoseStatus = "checking"
    quote: str = ""


class Note(BaseModel):
    id: str
    call_id: str | None = None
    kind: NoteKind
    text: str
    quote: str = ""
    private: bool = False
    level: Literal["info", "watch", "urgent"] = "info"
    status: Literal["open", "done"] = "open"
    told_parent: bool = False      # for requests: next call told her it is done
    at: str                        # ISO 8601 with +05:30


class Caption(BaseModel):
    id: str
    who: Literal["amma", "helper"]
    text: str
    english: str = ""
    at: str


class Call(BaseModel):
    id: str
    slot: str                      # "08:00"
    attempt: int = 1
    state: CallState = "ringing"
    source: Literal["schedule", "demo", "test"] = "demo"
    started_at: str
    ended_at: str | None = None
    doses: list[Dose] = Field(default_factory=list)
    strip: StripOutcome | None = None
    captions: list[Caption] = Field(default_factory=list)
    summary: str = ""              # short English note for the child


class ChatMessage(BaseModel):
    id: str
    role: Literal["child", "helper"]
    text: str
    kind: Literal["text", "plan_draft"] = "text"
    at: str


class Weekly(BaseModel):
    title: str
    doses_taken: int
    doses_total: int
    doses_unsure: int
    highlights: list[str] = Field(default_factory=list)
    watch: list[str] = Field(default_factory=list)
    ask_her: str = ""


class Family(BaseModel):
    parent_name: str = "Mummy"
    child_name: str = "Rohan"
    language: str = "Hindi"


class AppState(BaseModel):
    mode: Literal["live", "rehearsal"]
    ready: bool                    # False when live mode has no Google project or login
    ready_message: str = ""
    family: Family
    plan: Plan | None = None       # confirmed plan
    draft: Plan | None = None      # waiting for the child's yes
    chat: list[ChatMessage] = Field(default_factory=list)
    calls: list[Call] = Field(default_factory=list)     # newest first
    notes: list[Note] = Field(default_factory=list)     # newest first, private ones removed
    weekly: Weekly | None = None
