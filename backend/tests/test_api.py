import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from app.main import create_app, event_stream
from app.models import HeardDose, SecondListen
from test_service import JPEG, FakeBrain, drain, make_service


def make_client(runner=None, **kw):
    svc, brain = make_service(runner, **kw)
    return TestClient(create_app(svc, static_dir=None, scheduler_seconds=3600)), svc, brain


async def hello_runner(call, ctx, audio_in, out, hooks):
    await hooks.caption("a1", "amma", "haan, dawai li", True)
    await hooks.record_live_dose("t", "taken", "haan, dawai li")
    await drain(audio_in)


def test_state_and_errors_are_plain():
    client, svc, _ = make_client()
    s = client.get("/api/state").json()
    assert s["mode"] == "rehearsal" and s["ready"] is True and s["plan"]["items"]
    assert client.post("/api/plan/confirm").json() == {"detail": "There is no plan waiting to be confirmed."}
    assert client.post("/api/chat", json={}).status_code == 422
    assert client.post("/api/notes/zzz/done").status_code == 404
    assert client.post("/api/calls/zzz/no_answer").status_code == 404


def test_demo_call_no_answer_reset_weekly():
    client, svc, _ = make_client()
    call = client.post("/api/demo/call", json={}).json()
    assert call["state"] == "ringing" and call["slot"] == "08:00"
    assert client.post("/api/demo/call").status_code == 409
    s = client.post(f"/api/calls/{call['id']}/no_answer").json()
    assert [c["attempt"] for c in s["calls"]] == [2, 1]
    assert client.post("/api/demo/weekly").json()["weekly"]["title"]
    reset = client.post("/api/demo/reset", json={"seed": "empty"}).json()
    assert reset["plan"] is None and reset["calls"] == [] and reset["weekly"] is None
    assert client.post("/api/demo/call").status_code == 409


def test_chat_and_confirm():
    client, svc, brain = make_client()
    client.post("/api/demo/reset", json={"seed": "empty"})
    s = client.post("/api/chat", json={"text": "Amma takes Telma 40 at 8 and Metformin 500 at 8 pm"}).json()
    assert s["draft"] and s["chat"][-1]["kind"] == "plan_draft"
    s = client.post("/api/plan/confirm").json()
    assert s["plan"] and s["draft"] is None


def test_chat_503_when_live_not_ready():
    client, *_ = make_client(mode="live", ready=(False, "No Google login yet."))
    r = client.post("/api/chat", json={"text": "hi"})
    assert r.status_code == 503 and r.json() == {"detail": "No Google login yet."}


def test_websocket_call_end_to_end_and_audio_deleted():
    client, svc, brain = make_client(hello_runner)
    brain.second = SecondListen(doses=[HeardDose(item_id="t", status="taken")])
    with client:
        call = client.post("/api/demo/call").json()
        with client.websocket_connect(f"/ws/call/{call['id']}") as ws:
            ws.send_bytes(b"\x01\x00" * 1600)
            assert ws.receive_json() == {"type": "caption", "id": "a1", "who": "amma",
                                         "text": "haan, dawai li", "final": True}
            ws.send_text(json.dumps({"type": "end"}))
            msgs = []
            while True:
                try:
                    msgs.append(ws.receive_json())
                except Exception:
                    break
            assert "ended" in [m["type"] for m in msgs]
        state = client.get("/api/state").json()
        done = state["calls"][0]
        assert done["state"] == "done" and done["doses"][0]["status"] == "taken"
        assert done["summary"] == "She said she took Telma 40."
        assert svc._rt == {} and brain.wav[:4] == b"RIFF"
        with client.websocket_connect(f"/ws/call/{call['id']}") as ws2:          # no longer ringing
            assert ws2.receive_json()["type"] == "error"


def test_websocket_dropped_mid_call_still_saves():
    client, svc, brain = make_client(hello_runner)
    with client:
        call = client.post("/api/demo/call").json()
        with client.websocket_connect(f"/ws/call/{call['id']}") as ws:
            ws.send_bytes(b"\x01\x00" * 800)
            ws.receive_json()
        for _ in range(100):
            state = client.get("/api/state").json()
            if state["calls"][0]["state"] == "done":
                break
            import time
            time.sleep(0.02)
        assert state["calls"][0]["state"] == "done"
        assert state["calls"][0]["doses"][0]["status"] == "unsure"


def test_strip_upload():
    holder = {}

    async def run(call, ctx, audio_in, out, hooks):
        await hooks.show_strip()
        await drain(audio_in)
    client, svc, brain = make_client(run)
    with client:
        call = client.post("/api/demo/call").json()
        r = client.post(f"/api/calls/{call['id']}/strip", files={"photo": ("a.jpg", JPEG, "image/jpeg")})
        assert r.status_code == 409                                  # not live yet
        with client.websocket_connect(f"/ws/call/{call['id']}") as ws:
            assert ws.receive_json() == {"type": "show_strip"}
            r = client.post(f"/api/calls/{call['id']}/strip", files={"photo": ("a.jpg", JPEG, "image/jpeg")})
            assert r.json()["result"] == "matches"
            assert ws.receive_json()["type"] == "strip_result"
            bad = client.post(f"/api/calls/{call['id']}/strip", files={"photo": ("a.txt", b"hello", "text/plain")})
            assert bad.status_code == 415 and "JPEG or PNG" in bad.json()["detail"]
            assert client.post(f"/api/calls/{call['id']}/strip").status_code == 422
            ws.send_text('{"type":"end"}')


async def test_event_stream_emits_changed():
    svc, _ = make_service()
    stream = event_stream(svc, ping_seconds=0.05)
    assert (await anext(stream)).startswith('data: {"type":"changed"}')
    assert (await anext(stream)).startswith(": ping")
    svc.changed()
    assert (await anext(stream)) == 'data: {"type": "changed"}\n\n'
    await stream.aclose()
    assert svc._subs == set()
