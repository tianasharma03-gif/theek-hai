"""Public hosting: separate visitors, access code, limits, startup refusal, local mode unchanged."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import build_app, create_app, event_stream
from app.models import Call
from app.public import Public, Limits
from app.service import Service
from app.store import Store
from app.visitors import Visitors
from test_service import JPEG, NOW, PLAN, FakeBrain, drain

CODE = "open-sesame"


async def hold(call, ctx, audio_in, out, hooks):
    await hooks.caption("a1", "amma", "haan, dawai li", True)
    await drain(audio_in)


def settings(**kw):
    base = dict(public_demo=True, access_code=CODE)
    base.update(kw)
    return Settings(**base)


def make_public(runner=hold, clock=None, cap=None, **kw):
    brain = FakeBrain()

    def factory():
        store = Store(":memory:")
        svc = Service(store, brain, clock=clock, run_call=runner)
        store.put("plan", "plan", PLAN)
        return svc, store
    return Public(settings(**kw), factory, cap=cap), brain


def make_app(runner=hold, clock=None, cap=None, **kw):
    pub, brain = make_public(runner, clock, cap, **kw)
    return create_app(None, static_dir=None, scheduler_seconds=3600, public=pub), pub, brain


def unlocked(app, code=CODE):
    c = TestClient(app)
    assert c.post("/api/access", json={"code": code}).status_code == 200
    return c


# ---- startup ----
def test_public_without_access_code_refuses_to_start(monkeypatch):
    monkeypatch.setenv("PUBLIC_DEMO", "1")
    monkeypatch.delenv("ACCESS_CODE", raising=False)
    monkeypatch.setenv("VOICE_MODE", "rehearsal")
    with pytest.raises(SystemExit) as e:
        build_app()
    assert "ACCESS_CODE" in str(e.value)


def test_public_with_short_code_refuses(monkeypatch):
    monkeypatch.setenv("PUBLIC_DEMO", "1")
    monkeypatch.setenv("ACCESS_CODE", "abc")
    monkeypatch.setenv("VOICE_MODE", "rehearsal")
    with pytest.raises(SystemExit):
        build_app()


def test_public_app_builds_with_code(monkeypatch):
    monkeypatch.setenv("PUBLIC_DEMO", "true")
    monkeypatch.setenv("ACCESS_CODE", CODE)
    monkeypatch.setenv("VOICE_MODE", "rehearsal")
    app = build_app()
    c = unlocked(app)
    s = c.get("/api/state").json()
    assert s["plan"] and s["calls"]                    # seeded with the sample week


# ---- local mode unchanged ----
def test_local_mode_is_open_and_shares_one_service(tmp_path):
    svc = Service(Store(tmp_path / "x.db"), FakeBrain(), clock=lambda: NOW)
    svc.store.put("plan", "plan", PLAN)
    app = create_app(svc, static_dir=None, scheduler_seconds=3600)
    a, b = TestClient(app), TestClient(app)
    assert a.get("/api/access").json() == {"public": False, "ok": True}
    assert a.get("/api/health").json() == {"ok": True}
    assert a.post("/api/demo/call").status_code == 200
    assert b.get("/api/state").json()["calls"][0]["state"] == "ringing"        # same store
    assert "set-cookie" not in a.get("/api/state").headers
    assert (tmp_path / "x.db").exists()


# ---- access code ----
def test_no_code_is_refused_everywhere():
    app, *_ = make_app()
    c = TestClient(app)
    assert c.get("/api/health").json() == {"ok": True}
    assert c.get("/api/access").json() == {"public": True, "ok": False}
    for method, path in [("get", "/api/state"), ("get", "/api/events"), ("post", "/api/chat"),
                         ("post", "/api/demo/call"), ("post", "/api/demo/reset"),
                         ("post", "/api/calls/x/strip"), ("post", "/api/plan/confirm")]:
        r = getattr(c, method)(path)
        assert r.status_code == 401, path
    with pytest.raises(Exception):
        with c.websocket_connect("/ws/call/x"):
            pass


def test_wrong_code_refused_and_right_code_works():
    app, *_ = make_app()
    c = TestClient(app)
    r = c.post("/api/access", json={"code": "nope"})
    assert r.status_code == 403 and "not right" in r.json()["detail"]
    assert c.get("/api/state").status_code == 401
    assert c.post("/api/access", json={}).status_code == 403
    r = c.post("/api/access", json={"code": CODE})
    assert r.status_code == 200
    cookies = r.headers.get_list("set-cookie")
    assert len(cookies) == 2 and all("HttpOnly" in x and "SameSite=Lax" in x for x in cookies)
    assert not any("Secure" in x for x in cookies)
    assert c.get("/api/state").status_code == 200


def test_cookies_are_secure_over_https():
    app, *_ = make_app()
    r = TestClient(app).post("/api/access", json={"code": CODE}, headers={"x-forwarded-proto": "https"})
    assert all("Secure" in x for x in r.headers.get_list("set-cookie"))


def test_forged_access_cookie_refused():
    app, *_ = make_app()
    c = TestClient(app)
    c.cookies.set("th_access", f"{int(time.time()) + 999}.{'0' * 64}")
    assert c.get("/api/state").status_code == 401
    c.cookies.set("th_access", "garbage")
    assert c.get("/api/state").status_code == 401


def test_access_cookie_from_another_code_refused():
    app1, *_ = make_app()
    app2, *_ = make_app(access_code="different-code")
    token = unlocked(app1).cookies.get("th_access")
    c = TestClient(app2)
    c.cookies.set("th_access", token)
    assert c.get("/api/state").status_code == 401


def test_wrong_guesses_are_rate_limited_even_for_the_right_code():
    app, *_ = make_app()
    c = TestClient(app)
    for _ in range(5):
        assert c.post("/api/access", json={"code": "bad"}).status_code == 403
    r = c.post("/api/access", json={"code": CODE})
    assert r.status_code == 429 and "wait" in r.json()["detail"]
    other = TestClient(app)                                     # another address is not blocked
    assert other.post("/api/access", json={"code": CODE}, headers={"x-forwarded-for": "9.9.9.9"}).status_code == 200


def test_global_guess_cap():
    app, pub, _ = make_app()
    pub.guesses.total = 3
    c = TestClient(app)
    for i in range(3):
        c.post("/api/access", json={"code": "bad"}, headers={"x-forwarded-for": f"1.1.1.{i}"})
    assert c.post("/api/access", json={"code": CODE}, headers={"x-forwarded-for": "8.8.8.8"}).status_code == 429


def test_websocket_refused_without_code_or_visitor_or_from_other_site():
    app, pub, _ = make_app()
    a = unlocked(app)
    call = a.post("/api/demo/call").json()
    anon = TestClient(app)
    with pytest.raises(Exception):
        with anon.websocket_connect(f"/ws/call/{call['id']}"):
            pass
    with pytest.raises(Exception):                                  # code but no demo of its own yet
        coded = TestClient(app)
        coded.cookies.set("th_access", a.cookies.get("th_access"))
        with coded.websocket_connect(f"/ws/call/{call['id']}"):
            pass
    with pytest.raises(Exception):
        with a.websocket_connect(f"/ws/call/{call['id']}", headers={"origin": "https://evil.example"}):
            pass
    assert a.get("/api/state").json()["calls"][0]["state"] == "ringing"       # nothing started it


# ---- separate visitors ----
def test_two_visitors_cannot_see_or_affect_each_other():
    app, pub, _ = make_app()
    a, b = unlocked(app), unlocked(app)
    assert a.cookies.get("th_visitor") != b.cookies.get("th_visitor")
    assert len(pub.visitors) == 2
    call_a = a.post("/api/demo/call").json()
    assert [c["state"] for c in b.get("/api/state").json()["calls"]] == []
    a.post("/api/chat", json={"text": "only for A"})
    assert "only for A" not in json.dumps(b.get("/api/state").json())
    # B starts its own call while A's is open: no clash
    call_b = b.post("/api/demo/call").json()
    assert call_b["id"] != call_a["id"]
    # guessed call id
    assert b.post(f"/api/calls/{call_a['id']}/no_answer").status_code == 404
    assert b.post(f"/api/calls/{call_a['id']}/strip", files={"photo": ("a.jpg", JPEG, "image/jpeg")}).status_code == 409
    with b.websocket_connect(f"/ws/call/{call_a['id']}") as ws:
        assert ws.receive_json()["type"] == "error"
    assert a.get("/api/state").json()["calls"][0]["state"] == "ringing"
    # A resets; B keeps its own data
    a.post("/api/demo/reset", json={"seed": "empty"})
    assert a.get("/api/state").json()["plan"] is None
    assert b.get("/api/state").json()["plan"] is not None


def test_websocket_runs_in_the_visitors_own_demo():
    app, pub, _ = make_app()
    a, b = unlocked(app), unlocked(app)
    call = a.post("/api/demo/call").json()
    with a.websocket_connect(f"/ws/call/{call['id']}") as ws:
        assert ws.receive_json()["type"] == "caption"
        assert a.get("/api/state").json()["calls"][0]["state"] == "live"
        assert b.get("/api/state").json()["calls"] == []
        ws.send_text('{"type":"end"}')
    a_svc = pub.visitors.get(a.cookies.get("th_visitor")).service
    b_svc = pub.visitors.get(b.cookies.get("th_visitor")).service
    assert a_svc is not b_svc and a_svc.store is not b_svc.store


def test_unknown_visitor_cookie_gets_a_fresh_id_and_events_never_create():
    app, pub, _ = make_app()
    token = unlocked(app).cookies.get("th_access")
    c = TestClient(app)
    c.cookies.set("th_access", token)
    c.cookies.set("th_visitor", "someone-elses-guess")
    assert c.get("/api/events").status_code == 409                    # SSE does not create demos
    assert len(pub.visitors) == 1
    r = c.get("/api/state")
    assert r.status_code == 200 and "th_visitor=" in r.headers["set-cookie"]
    assert "someone-elses-guess" not in r.headers["set-cookie"]
    assert len(pub.visitors) == 2


async def test_event_stream_ends_when_visitor_is_dropped():
    state = {"alive": True}
    svc = Service(Store(":memory:"), FakeBrain())
    stream = event_stream(svc, ping_seconds=0.01, alive=lambda: state["alive"])
    assert (await anext(stream)).startswith("data:")
    state["alive"] = False
    with pytest.raises(StopAsyncIteration):
        await anext(stream)


# ---- idle, cap, busy ----
def _visitors(**kw):
    t = {"now": 0.0}

    def factory():
        store = Store(":memory:")
        return Service(store, FakeBrain()), store
    return Visitors(factory, clock=lambda: t["now"], **kw), t


def test_idle_visitors_are_dropped_but_never_one_with_a_call():
    vs, t = _visitors(idle_seconds=100, cap=10)
    idle, busy = vs.create(), vs.create()
    busy.service.store.put("call", "c1", Call(id="c1", slot="08:00", state="live", started_at="2026-12-13T08:00:00+05:30"))
    t["now"] = 500
    assert vs.expire() == 1
    assert vs.get(idle.id) is None and vs.get(busy.id) is busy
    busy.service.store.put("call", "c1", Call(id="c1", slot="08:00", state="done", started_at="2026-12-13T08:00:00+05:30"))
    busy.open_calls = 1                                            # an open socket also counts
    t["now"] = 5000
    assert vs.expire() == 0
    busy.open_calls = 0
    t["now"] = 9000
    assert vs.expire() == 1 and len(vs) == 0


def test_cap_drops_the_oldest_idle_and_refuses_when_all_busy():
    vs, t = _visitors(idle_seconds=10_000, cap=2)
    a = vs.create(); t["now"] = 1
    b = vs.create(); t["now"] = 2
    c = vs.create()
    assert len(vs) == 2 and vs.get(a.id) is None and vs.get(b.id, touch=False) is b and c
    for v in (b, c):
        v.open_calls = 1
    assert vs.create() is None
    app_full, pub, _ = make_app(cap=1)
    unlocked(app_full)
    pub.visitors.all()[0].open_calls = 1
    r = TestClient(app_full).post("/api/access", json={"code": CODE})
    assert r.status_code == 503 and "full" in r.json()["detail"]


# ---- limits ----
def test_calls_per_visitor_limit_counts_when_the_call_goes_live():
    app, pub, _ = make_app(calls_per_visitor=1)
    a, b = unlocked(app), unlocked(app)
    for _ in range(2):                                               # ringing calls that never connect cost nothing
        c = a.post("/api/demo/call").json()
        a.post("/api/demo/reset", json={"seed": "empty"})
        a.post("/api/chat", json={"text": "plan"}); a.post("/api/plan/confirm")
    c = a.post("/api/demo/call").json()
    with a.websocket_connect(f"/ws/call/{c['id']}") as ws:
        ws.receive_json()
        ws.send_text('{"type":"end"}')
    for _ in range(100):
        if a.get("/api/state").json()["calls"][0]["state"] == "done":
            break
        time.sleep(0.02)
    r = a.post("/api/demo/call")
    assert r.status_code == 429 and "all of your demo calls" in r.json()["detail"]
    assert b.post("/api/demo/call").status_code == 200               # others are not affected


def test_total_calls_per_day_limit_and_day_rollover():
    day = {"d": "2026-12-13"}
    app, pub, _ = make_app(calls_per_day=1)
    pub.limits.today = lambda: day["d"]
    a, b = unlocked(app), unlocked(app)
    c = a.post("/api/demo/call").json()
    with a.websocket_connect(f"/ws/call/{c['id']}") as ws:
        ws.receive_json()
        ws.send_text('{"type":"end"}')
    r = b.post("/api/demo/call")
    assert r.status_code == 429 and "all of today's voice calls" in r.json()["detail"]
    day["d"] = "2026-12-14"
    assert b.post("/api/demo/call").status_code == 200


def test_simultaneous_live_calls_limit():
    app, pub, _ = make_app(max_live_calls=1)
    a, b = unlocked(app), unlocked(app)
    ca = a.post("/api/demo/call").json()
    cb = b.post("/api/demo/call").json()                              # b is ringing before a connects
    with a.websocket_connect(f"/ws/call/{ca['id']}") as wa:
        wa.receive_json()
        assert pub.limits.live == 1
        with b.websocket_connect(f"/ws/call/{cb['id']}") as wb:
            msg = wb.receive_json()
            assert msg["type"] == "error" and "busy" in msg["message"]
        assert b.get("/api/state").json()["calls"][0]["state"] == "ringing"
        a2 = unlocked(app)
        assert a2.post("/api/demo/call").status_code == 429            # new calls refused up front too
        wa.send_text('{"type":"end"}')
    for _ in range(100):
        if pub.limits.live == 0:
            break
        time.sleep(0.02)
    assert pub.limits.live == 0
    with b.websocket_connect(f"/ws/call/{cb['id']}") as wb:           # slot is free again
        assert wb.receive_json()["type"] == "caption"
        wb.send_text('{"type":"end"}')


def test_chat_limits_per_visitor_total_and_length():
    app, pub, brain = make_app(chats_per_visitor=2, chats_per_day=3)
    a, b = unlocked(app), unlocked(app)
    assert a.post("/api/chat", json={"text": "x" * 2001}).status_code == 413
    for _ in range(2):
        assert a.post("/api/chat", json={"text": "hello"}).status_code == 200
    r = a.post("/api/chat", json={"text": "hello"})
    assert r.status_code == 429 and "chat limit" in r.json()["detail"]
    assert brain.draft_calls == 2                                      # the refused one never reached the model
    assert b.post("/api/chat", json={"text": "hello"}).status_code == 200
    r = b.post("/api/chat", json={"text": "hello"})
    assert r.status_code == 429 and "The demo has reached" in r.json()["detail"]


def test_strip_limits_count_only_photos_in_a_live_call():
    app, pub, brain = make_app(strips_per_visitor=1)
    brain.strips = [__import__("app.models", fromlist=["StripRead"]).StripRead(readable=True, brand="Telma", strength="40")] * 4
    a = unlocked(app)
    call = a.post("/api/demo/call").json()
    files = {"photo": ("a.jpg", JPEG, "image/jpeg")}
    assert a.post(f"/api/calls/{call['id']}/strip", files=files).status_code == 409      # not live: free
    with a.websocket_connect(f"/ws/call/{call['id']}") as ws:
        ws.receive_json()
        assert a.post(f"/api/calls/{call['id']}/strip", files=files).status_code == 200
        r = a.post(f"/api/calls/{call['id']}/strip", files=files)
        assert r.status_code == 429 and "photo limit" in r.json()["detail"]
        ws.send_text('{"type":"end"}')


def test_limits_unit_defaults():
    lim = Limits(Settings())
    assert (lim.cap["call"], lim.max_live) == ((60, 8), 3)


# ---- no scheduled calls ----
def test_public_mode_never_starts_scheduled_calls_but_times_out_unanswered_rings():
    from test_service import NOW
    app, pub, _ = make_app(clock=lambda: NOW)                          # clock sits at 08:00:30, plan has 08:00
    a = unlocked(app)
    for _ in range(3):
        pub.sweep()
    assert a.get("/api/state").json()["calls"] == []
    a.post("/api/demo/call")
    v = pub.visitors.get(a.cookies.get("th_visitor"))
    from datetime import timedelta
    later = NOW + timedelta(seconds=120)
    v.service.clock = lambda: later
    pub.sweep()
    states = [c["state"] for c in a.get("/api/state").json()["calls"]]
    assert "no_answer" in states
