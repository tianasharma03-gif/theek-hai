"""Settings read from .env at the project root. Key values are never printed or returned."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
NOT_CONNECTED = "Google isn't connected yet. Add your project to .env and sign in."

_ready_cache: dict[tuple, tuple[bool, str]] = {}


def _first(*names: str, default: str = "") -> str:
    for n in names:
        v = os.environ.get(n, "").strip()
        if v:
            return v
    return default


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        v = int(os.environ.get(name, "").strip())
    except ValueError:
        return default
    return v if v >= 0 else default


@dataclass(frozen=True)
class Settings:
    voice_mode: str = "rehearsal"          # "live" | "rehearsal"
    project: str = ""
    location: str = "asia-south1"          # live model region ("global" is not supported for live)
    live_model: str = "gemini-3.8-live"
    helper_model: str = "gemini-4-hydrogen"
    helper_location: str = "global"
    caption_model: str = "gemini-3.5-flash-lite"   # fast, for the English line under each caption
    voice_name: str = "Leda"               # a Gemini prebuilt voice: young and friendly
    voice_language: str = "hi-IN"
    db_path: str = str(ROOT / "theek_hai.db")
    # Public hosting (all off unless PUBLIC_DEMO=1). Counters live in memory and reset on restart.
    public_demo: bool = False
    access_code: str = ""
    calls_per_day: int = 60                # all visitors together
    calls_per_visitor: int = 8
    max_live_calls: int = 3                # at the same moment
    chats_per_day: int = 300
    chats_per_visitor: int = 40
    strips_per_day: int = 60
    strips_per_visitor: int = 10

    @classmethod
    def load(cls) -> "Settings":
        load_dotenv(ROOT / ".env", override=False)
        mode = _first("VOICE_MODE", default="rehearsal").lower()
        if mode not in ("live", "rehearsal"):
            mode = "rehearsal"
        db = _first("DB_PATH", "THEEK_HAI_DB", default=str(ROOT / "theek_hai.db"))
        if not os.path.isabs(db):
            db = str(ROOT / db)
        return cls(
            voice_mode=mode,
            project=_first("GOOGLE_CLOUD_PROJECT", "PROJECT"),
            location=_first("GOOGLE_CLOUD_LOCATION", "LOCATION", default="asia-south1"),
            live_model=_first("LIVE_MODEL", default="gemini-3.8-live"),
            helper_model=_first("HELPER_MODEL", default="gemini-4-hydrogen"),
            caption_model=_first("CAPTION_MODEL", default="gemini-3.5-flash-lite"),
            helper_location=_first("HELPER_LOCATION", default="global"),
            voice_name=_first("VOICE_NAME", default="Leda"),
            voice_language=_first("VOICE_LANGUAGE", default="hi-IN"),
            db_path=db,
            public_demo=_flag("PUBLIC_DEMO"),
            access_code=os.environ.get("ACCESS_CODE", "").strip(),
            calls_per_day=_int("DAILY_CALLS_TOTAL", 60),
            calls_per_visitor=_int("DAILY_CALLS_PER_VISITOR", 8),
            max_live_calls=_int("MAX_LIVE_CALLS", 3),
            chats_per_day=_int("DAILY_CHATS_TOTAL", 300),
            chats_per_visitor=_int("DAILY_CHATS_PER_VISITOR", 40),
            strips_per_day=_int("DAILY_STRIPS_TOTAL", 60),
            strips_per_visitor=_int("DAILY_STRIPS_PER_VISITOR", 10),
        )

    @property
    def api_key(self) -> str:
        return os.environ.get("GOOGLE_API_KEY", "").strip()

    def readiness(self) -> tuple[bool, str]:
        if self.voice_mode == "rehearsal":
            return True, ""
        cache_key = (self.project, bool(self.api_key))
        if cache_key in _ready_cache:
            return _ready_cache[cache_key]
        ok = False
        if self.api_key:
            ok = True
        elif self.project:
            try:
                import google.auth

                google.auth.default()
                ok = True
            except Exception:
                ok = False
        result = (True, "") if ok else (False, NOT_CONNECTED)
        if ok:
            _ready_cache[cache_key] = result
        return result
