"""Public hosting: access code, per-browser visitors, and daily limits that protect the owner's credits.
Everything here is off unless PUBLIC_DEMO=1. Counters are in memory: a restart resets them."""
from __future__ import annotations

import hashlib
import hmac
import time
from collections import deque
from datetime import datetime
from zoneinfo import ZoneInfo

from starlette.requests import HTTPConnection

from .config import Settings
from .models import Call
from .service import RING_FOR, Service, ServiceError
from .visitors import Visitor, Visitors

IST = ZoneInfo("Asia/Kolkata")
VISITOR_COOKIE = "th_visitor"
ACCESS_COOKIE = "th_access"
ACCESS_SECONDS = 24 * 60 * 60
MIN_CODE_LENGTH = 6
MAX_CHAT_CHARS = 2000
GUESS_WINDOW = 10 * 60
GUESSES_PER_IP = 5
GUESSES_ALL = 100

MSG = {
    "need_code": "Please enter the access code first.",
    "wrong_code": "That code is not right. Please check it and try again.",
    "too_many": "Too many wrong tries. Please wait a few minutes and try again.",
    "full": "The demo is full right now. Please try again in a few minutes.",
    "no_visitor": "Please reload the page.",
    "long": "That message is too long. Please shorten it.",
}
DAILY_MSG = {
    ("call", "total"): "The demo has used all of today's voice calls. Please try again tomorrow.",
    ("call", "visitor"): "You have used all of your demo calls for today. Please try again tomorrow.",
    ("chat", "total"): "The demo has reached today's chat limit. Please try again tomorrow.",
    ("chat", "visitor"): "You have reached today's chat limit. Please try again tomorrow.",
    ("strip", "total"): "The demo has reached today's medicine photo limit. Please try again tomorrow.",
    ("strip", "visitor"): "You have reached today's medicine photo limit. Please try again tomorrow.",
}
LIVE_BUSY = "The demo is busy with other calls right now. Please try again in a minute."


def validate(settings: Settings) -> None:
    """Refuse to start a public demo that anyone could run up a bill on."""
    if not settings.public_demo:
        return
    if not settings.access_code:
        raise SystemExit("PUBLIC_DEMO is on but ACCESS_CODE is not set. Set ACCESS_CODE to a secret code "
                         "(at least 6 characters) and start again. Nothing was started.")
    if len(settings.access_code) < MIN_CODE_LENGTH:
        raise SystemExit(f"ACCESS_CODE is too short. Use at least {MIN_CODE_LENGTH} characters. Nothing was started.")


def client_ip(conn: HTTPConnection) -> str:
    fwd = conn.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return conn.client.host if conn.client else "?"


def is_secure(conn: HTTPConnection) -> bool:
    proto = conn.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return conn.url.scheme in ("https", "wss") or proto == "https"


def cookie_header(name: str, value: str, secure: bool, max_age: int) -> str:
    return f"{name}={value}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Lax" + ("; Secure" if secure else "")


class Limits:
    """Daily counters (India date) and live-call slots."""
    def __init__(self, s: Settings, today=None):
        self.cap = {"call": (s.calls_per_day, s.calls_per_visitor),
                    "chat": (s.chats_per_day, s.chats_per_visitor),
                    "strip": (s.strips_per_day, s.strips_per_visitor)}
        self.max_live = s.max_live_calls
        self.today = today or (lambda: datetime.now(IST).date().isoformat())
        self._day = self.today()
        self._total: dict[str, int] = {}
        self._per: dict[tuple[str, str], int] = {}
        self._live: set[str] = set()

    def _roll(self) -> None:
        d = self.today()
        if d != self._day:
            self._day, self._total, self._per = d, {}, {}

    def check(self, kind: str, vid: str) -> str | None:
        self._roll()
        total_cap, visitor_cap = self.cap[kind]
        if self._total.get(kind, 0) >= total_cap:
            return DAILY_MSG[(kind, "total")]
        if self._per.get((kind, vid), 0) >= visitor_cap:
            return DAILY_MSG[(kind, "visitor")]
        return None

    def count(self, kind: str, vid: str) -> None:
        self._roll()
        self._total[kind] = self._total.get(kind, 0) + 1
        self._per[(kind, vid)] = self._per.get((kind, vid), 0) + 1

    def used(self, kind: str) -> int:
        self._roll()
        return self._total.get(kind, 0)

    def check_call(self, vid: str) -> str | None:
        return self.check("call", vid) or (LIVE_BUSY if len(self._live) >= self.max_live else None)

    def acquire_live(self, vid: str, call_id: str) -> str | None:
        """Called when a call really goes live (that is when money is spent). Counts it and takes a slot."""
        msg = self.check_call(vid)
        if msg:
            return msg
        self.count("call", vid)
        self._live.add(call_id)
        return None

    def release_live(self, call_id: str) -> None:
        self._live.discard(call_id)

    @property
    def live(self) -> int:
        return len(self._live)


class GuessLimiter:
    """Wrong access codes: a few per address, and a larger total for everyone together."""
    def __init__(self, clock=time.monotonic, window=GUESS_WINDOW, per_ip=GUESSES_PER_IP, total=GUESSES_ALL):
        self.clock, self.window, self.per_ip, self.total = clock, window, per_ip, total
        self._ip: dict[str, deque] = {}
        self._all: deque = deque()

    def _trim(self, q: deque) -> None:
        cut = self.clock() - self.window
        while q and q[0] < cut:
            q.popleft()

    def blocked(self, ip: str) -> bool:
        self._trim(self._all)
        q = self._ip.get(ip)
        if q is not None:
            self._trim(q)
            if not q:
                self._ip.pop(ip, None)
        return len(self._all) >= self.total or (q is not None and len(q) >= self.per_ip)

    def fail(self, ip: str) -> None:
        now = self.clock()
        self._ip.setdefault(ip, deque()).append(now)
        self._all.append(now)
        if len(self._ip) > 5000:
            for k in list(self._ip):
                self._trim(self._ip[k])
                if not self._ip[k]:
                    del self._ip[k]


class Public:
    def __init__(self, settings: Settings, factory, clock=time.time, mono=time.monotonic, today=None,
                 idle_seconds=None, cap=None):
        validate(settings)
        self.settings, self.clock = settings, clock
        kw = {k: v for k, v in (("idle_seconds", idle_seconds), ("cap", cap)) if v is not None}
        self.visitors = Visitors(factory, clock=mono, **kw)
        self.limits = Limits(settings, today)
        self.guesses = GuessLimiter(clock=mono)
        self._key = settings.access_code.encode()

    # ---- access code ----
    @staticmethod
    def _digest(s: str) -> bytes:
        return hashlib.sha256(s.encode()).digest()

    def code_ok(self, supplied: str) -> bool:
        return hmac.compare_digest(self._digest(supplied or ""), self._digest(self.settings.access_code))

    def _sign(self, exp: int) -> str:
        return hmac.new(self._key, f"theek-hai-access:{exp}".encode(), hashlib.sha256).hexdigest()

    def make_token(self) -> str:
        exp = int(self.clock()) + ACCESS_SECONDS
        return f"{exp}.{self._sign(exp)}"

    def has_access(self, conn: HTTPConnection) -> bool:
        token = conn.cookies.get(ACCESS_COOKIE, "")
        exp_s, _, sig = token.partition(".")
        if not exp_s.isdigit() or not sig:
            return False
        exp = int(exp_s)
        return exp > self.clock() and hmac.compare_digest(sig.encode(), self._sign(exp).encode())

    def try_code(self, conn: HTTPConnection, supplied: str) -> None:
        """Raises ServiceError when refused. On success queues the access cookie."""
        ip = client_ip(conn)
        if self.guesses.blocked(ip):
            raise ServiceError(429, MSG["too_many"])
        if not self.code_ok(supplied):
            self.guesses.fail(ip)
            raise ServiceError(403, MSG["wrong_code"])
        queue_cookie(conn, cookie_header(ACCESS_COOKIE, self.make_token(), is_secure(conn), ACCESS_SECONDS))

    # ---- visitors ----
    def visitor(self, conn: HTTPConnection, create: bool) -> Visitor:
        """The visitor for this browser. HTTP may create one; SSE and WebSocket never do."""
        v = self.visitors.get(conn.cookies.get(VISITOR_COOKIE))
        if v is not None:
            return v
        if not create:
            raise ServiceError(409, MSG["no_visitor"])
        v = self.visitors.create()
        if v is None:
            raise ServiceError(503, MSG["full"])
        queue_cookie(conn, cookie_header(VISITOR_COOKIE, v.id, is_secure(conn), 30 * 24 * 3600))
        return v

    def require(self, conn: HTTPConnection, create: bool = True) -> Visitor:
        if not self.has_access(conn):
            raise ServiceError(401, MSG["need_code"])
        return self.visitor(conn, create)

    # ---- limits ----
    def guard_call(self, v: Visitor) -> None:
        msg = self.limits.check_call(v.id)
        if msg:
            raise ServiceError(429, msg)

    def guard_chat(self, v: Visitor, text: str) -> None:
        if len(text) > MAX_CHAT_CHARS:
            raise ServiceError(413, MSG["long"])
        msg = self.limits.check("chat", v.id)
        if msg:
            raise ServiceError(429, msg)
        self.limits.count("chat", v.id)

    def guard_strip(self, v: Visitor) -> None:
        msg = self.limits.check("strip", v.id)
        if msg:
            raise ServiceError(429, msg)
        self.limits.count("strip", v.id)

    # ---- housekeeping ----
    def sweep(self) -> None:
        """Drop idle visitors. Also end calls nobody picked up (scheduled calls never start by themselves)."""
        self.visitors.expire()
        for v in self.visitors.all():
            svc: Service = v.service
            for c in svc.store.all("call", Call):
                if c.state == "ringing" and svc.now() - datetime.fromisoformat(c.started_at) > RING_FOR:
                    svc.no_answer(c.id)
                    break


def queue_cookie(conn: HTTPConnection, header: str) -> None:
    conn.scope.setdefault("th_cookies", []).append(header)


class CookieMiddleware:
    """Adds the queued Set-Cookie headers to whatever response goes out (errors and streams too)."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def wrapped(message):
            if message["type"] == "http.response.start" and scope.get("th_cookies"):
                headers = list(message.get("headers", []))
                headers += [(b"set-cookie", h.encode("latin-1")) for h in scope["th_cookies"]]
                message = {**message, "headers": headers}
            await send(message)
        await self.app(scope, receive, wrapped)


def same_origin(conn: HTTPConnection) -> bool:
    """Browsers send Origin on WebSocket handshakes. A different site must not drive a call."""
    origin = conn.headers.get("origin")
    if not origin:
        return True
    host = conn.headers.get("host", "")
    return origin.split("://", 1)[-1].rstrip("/") == host
