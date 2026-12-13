import asyncio
import json
from datetime import datetime

import pytest
from app.models import (HeardDose, HeardNote, Plan, PlanItem, SecondListen, StripRead)
from app.service import IST, Service, ServiceError
from app.store import Store

NOW = datetime(2026, 12, 13, 8, 0, 30, tzinfo=IST)
PLAN = Plan(items=[
    PlanItem(id="t", kind="medicine", name="Telma", strength="40", time="08:00"),
    PlanItem(id="m", kind="medicine", name="Metformin", strength="500", time="20:00"),
    PlanItem(id="w", kind="activity", name="Walk"),
])
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 20


class FakeBrain:
    def __init__(self):
        self.second = SecondListen()
        self.second_error = None
        self.plan = PLAN.model_copy(deep=True)
        self.strips = [StripRead(readable=True, brand="Telma", strength="40")] * 2
        self.wav = None
        self.draft_calls = 0

    async def draft_plan(self, text, current):
        self.draft_calls += 1
        return self.plan.model_copy(deep=True)

    async def read_strip(self, jpeg):
        r = self.strips.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    async def listen_again(self, wav, items, asked=None):
        self.wav = wav
        if self.second_error:
            raise self.second_error
        return self.second

    async def to_english(self, text):
        return "EN " + text


class FakeOut:
    def __init__(self):
        self.messages, self.pcm = [], []

    async def audio(self, pcm24k):
        self.pcm.append(pcm24k)

    async def send(self, message):
        self.messages.append(message)

    def types(self):
        return [m["type"] for m in self.messages]


def make_service(runner=None, brain=None, **kw):
    brain = brain or FakeBrain()
    svc = Service(Store(":memory:"), brain, clock=lambda: NOW, run_call=runner, **kw)
    svc.store.put("plan", "plan", PLAN)
    return svc, brain


async def audio(*chunks, then_raise=None):
    for c in chunks:
        yield c
    if then_raise:
        raise then_raise


async def drain(audio_in):
    async for _ in audio_in:
        pass


def runner_with(script):
    """Runner that runs script(hooks, ctx) then waits for the audio to end."""
    async def run(call, ctx, audio_in, out, hooks):
        await script(hooks, ctx)
        await drain(audio_in)
    return run


async def run_call(svc, source, out=None, slot="08:00"):
    out = out or FakeOut()
    call = svc.start_call(slot)
    await svc.handle_call(call.id, source, out)
    await svc.wait_idle()
    return svc.call(call.id), out


# ---- review focus 1: "Le lungi" must never end as taken ----
async def test_le_lungi_never_taken():
    async def script(hooks, ctx):
        await hooks.record_live_dose("t", "later", "le lungi")
    svc, brain = make_service(runner_with(script))
    brain.second = SecondListen(doses=[HeardDose(item_id="t", status="later")])
    call, _ = await run_call(svc, audio(b"\0\0"))
    assert call.doses[0].status == "later" and call.state == "done"
    assert "later" in call.summary


async def test_one_listener_taken_is_unsure_and_later_then_end_stays_later():
    async def script(hooks, ctx):
        await hooks.record_live_dose("t", "later", "baad mein")
        await hooks.record_live_dose("zzz", "taken", "ignored")      # unknown item ignored
    svc, brain = make_service(runner_with(script))
    call, _ = await run_call(svc, audio(b"\0\0"))
    assert call.doses[0].status == "later"                           # no second listener result at all

    async def script2(hooks, ctx):
        await hooks.record_live_dose("t", "taken", "li")
        await hooks.record_live_dose("t", "later", "actually later")    # overwrites
    svc, brain = make_service(runner_with(script2))
    brain.second = SecondListen(doses=[HeardDose(item_id="t", status="taken")])
    call, _ = await run_call(svc, audio(b"\0\0"))
    assert call.doses[0].status == "unsure"


# ---- review focus 2: second listener down ----
async def test_second_listener_down_is_unsure():
    async def script(hooks, ctx):
        await hooks.record_live_dose("t", "taken", "haan li")
    svc, brain = make_service(runner_with(script))
    brain.second_error = RuntimeError("down")
    call, _ = await run_call(svc, audio(b"\0\0"))
    d = call.doses[0]
    assert (d.live, d.second, d.status) == ("taken", None, "unsure")
    assert call.summary.startswith("Not sure about Telma 40. Please check with her.")


async def test_both_taken_summary():
    async def script(hooks, ctx):
        await hooks.record_live_dose("t", "taken", "li")
    svc, brain = make_service(runner_with(script))
    brain.second = SecondListen(doses=[HeardDose(item_id="t", status="taken")],
                                notes=[HeardNote(kind="happy", text="She enjoyed the walk")])
    call, _ = await run_call(svc, audio(b"\0\0"))
    assert call.doses[0].status == "taken"
    assert call.summary == "She said she took Telma 40. She enjoyed the walk."


# ---- review focus 3: private note never reaches state ----
async def test_private_note_never_in_state():
    async def script(hooks, ctx):
        await hooks.caption("a1", "amma", "Rohan ko mat batana, ghutno mein dard hai", True)
        await hooks.add_note("health", "Knee pain", "ghutno mein dard", True)
        await hooks.add_note("happy", "Enjoyed the park", "", False)
    svc, brain = make_service(runner_with(script))
    call, _ = await run_call(svc, audio(b"\0\0"))
    await svc.wait_idle()
    dump = svc.state().model_dump_json()
    assert "Knee pain" not in dump and "ghutno" not in dump and "mat batana" not in dump
    assert "Knee pain" not in svc.call(call.id).summary
    shown = [c for c in svc.state().calls if c.id == call.id][0]
    assert shown.captions == []
    assert [n.text for n in svc.state().notes] == ["Enjoyed the park"]
    assert len(svc.call(call.id).captions) == 1          # kept in storage


async def test_second_listener_privacy_upgrade_and_no_duplicates():
    async def script(hooks, ctx):
        await hooks.add_note("health", "Knee hurts", "", False)
    svc, brain = make_service(runner_with(script))
    brain.second = SecondListen(notes=[HeardNote(kind="health", text="Knee ache", private=True),
                                       HeardNote(kind="food", text="Ate dal")])
    call, _ = await run_call(svc, audio(b"\0\0"))
    notes = svc._notes()
    assert sorted(n.kind for n in notes) == ["food", "health"]
    assert [n for n in notes if n.kind == "health"][0].private
    assert "Knee" not in svc.state().model_dump_json()
    assert "Ate dal." in svc.call(call.id).summary


# ---- review focus 4: dropped call still finishes and saves ----
async def test_dropped_socket_still_finishes_and_saves():
    async def run(call, ctx, audio_in, out, hooks):
        await hooks.record_live_dose("t", "taken", "li")
        await hooks.caption("a1", "amma", "haan maine", False)     # mid-sentence
        async for _ in audio_in:
            pass
    svc, brain = make_service(run)
    boom = ConnectionError("socket gone")
    call, out = await run_call(svc, audio(b"\x01\x00" * 800, b"\x02\x00" * 800, then_raise=boom))
    assert call.state == "done" and call.ended_at
    assert call.doses[0].live == "taken" and call.doses[0].status == "unsure"
    assert brain.wav[:4] == b"RIFF" and len(brain.wav) == 44 + 3200
    assert "ended" in out.types()
    assert svc._rt == {}                                           # audio deleted


async def test_runner_error_ends_cleanly_with_plain_message():
    async def run(call, ctx, audio_in, out, hooks):
        raise RuntimeError("secret traceback text")
    svc, brain = make_service(run)
    call, out = await run_call(svc, audio(b"\0\0"))
    assert call.state == "done"
    err = [m for m in out.messages if m["type"] == "error"]
    assert err and "secret" not in json.dumps(err) and "Traceback" not in json.dumps(err)
    assert out.types()[-1] == "ended"


async def test_end_before_runner_finishes_cancels_runner():
    async def run(call, ctx, audio_in, out, hooks):
        await asyncio.sleep(60)            # rehearsal-like: ignores audio
    svc, brain = make_service(run, grace_seconds=0.05)
    call, out = await run_call(svc, audio(b"\0\0"))
    assert call.state == "done" and "ended" in out.types()


async def test_ended_sent_before_slow_second_listener_and_socket_close_is_fine():
    gate = asyncio.Event()

    class SlowBrain(FakeBrain):
        async def listen_again(self, wav, items, asked=None):
            gate.set()
            await asyncio.sleep(0.05)
            return self.second

    class BrokenOut(FakeOut):
        async def send(self, message):
            await super().send(message)
            if message["type"] == "ended":
                raise ConnectionError("closed")

    svc, _ = make_service(runner_with(lambda h, c: asyncio.sleep(0)), brain=SlowBrain())
    call, out = await run_call(svc, audio(b"\0\0"), BrokenOut())
    assert out.types()[-1] == "ended" and call.state == "done"


async def test_second_socket_and_non_ringing_rejected():
    svc, _ = make_service(runner_with(lambda h, c: asyncio.sleep(0.05)))
    call = svc.start_call("08:00")
    first = asyncio.create_task(svc.handle_call(call.id, audio(b"\0\0"), FakeOut()))
    await asyncio.sleep(0.01)
    out2 = FakeOut()
    await svc.handle_call(call.id, audio(), out2)
    assert out2.types() == ["error"]
    await first
    await svc.wait_idle()
    out3 = FakeOut()
    await svc.handle_call(call.id, audio(), out3)             # now done
    assert out3.types() == ["error"]


async def test_not_ready_live_mode():
    svc, _ = make_service(runner_with(lambda h, c: asyncio.sleep(0)), mode="live",
                          ready=(False, "Sign in to Google first."))
    call, out = await run_call(svc, audio())
    assert out.messages == [{"type": "error", "message": "Sign in to Google first."}]
    assert call.state == "done" and call.doses[0].status == "unsure"
    with pytest.raises(ServiceError) as e:
        await svc.chat("hello")
    assert e.value.status == 503 and e.value.detail == "Sign in to Google first."
    assert svc.state().ready is False


# ---- urgent ----
async def test_urgent_once_per_call_and_second_listener_adds_if_missed():
    async def script(hooks, ctx):
        await hooks.caption("a1", "amma", "main gir gayi thi", True)
        await hooks.caption("a2", "amma", "seene mein dard", True)
        await hooks.raise_urgent("fall", "")
    svc, brain = make_service(runner_with(script))
    brain.second = SecondListen(notes=[HeardNote(kind="urgent", text="She fell")])
    call, out = await run_call(svc, audio(b"\0\0"))
    urgent = [n for n in svc._notes() if n.kind == "urgent"]
    assert len(urgent) == 1 and urgent[0].level == "urgent"
    assert out.types().count("urgent") == 1

    async def quiet(hooks, ctx):
        await hooks.caption("a1", "amma", "sab theek hai", True)
    svc, brain = make_service(runner_with(quiet))
    brain.second = SecondListen(notes=[HeardNote(kind="urgent", text="She fainted", private=True)])
    await run_call(svc, audio(b"\0\0"))
    assert [n.text for n in svc.state().notes] == ["She fainted"]


async def test_captions_saved_with_english_and_notifications():
    async def script(hooks, ctx):
        await hooks.caption("a1", "amma", "namaste", True)
    svc, _ = make_service(runner_with(script))
    q = svc.subscribe()
    call, out = await run_call(svc, audio(b"\0\0"))
    assert svc.call(call.id).captions[0].english == "EN namaste"
    assert {"type": "english", "id": "a1", "text": "EN namaste"} in out.messages
    assert q.get_nowait() == {"type": "changed"}


# ---- strip ----
async def test_strip_flow_never_sets_taken():
    holder = {}

    async def run(call, ctx, audio_in, out, hooks):
        holder["hooks"] = hooks
        await drain(audio_in)
    svc, brain = make_service(run)
    call = svc.start_call("08:00")
    out = FakeOut()
    task = asyncio.create_task(svc.handle_call(call.id, _slow_audio(), out))
    await asyncio.sleep(0.02)
    result = await svc.strip(call.id, JPEG)
    assert result.result == "matches" and result.item_id == "t"
    assert {"type": "strip_result", "outcome": result.model_dump()} in out.messages
    assert holder["hooks"].next_strip_outcome() == result and holder["hooks"].next_strip_outcome() is None
    assert svc.call(call.id).strip == result and svc.call(call.id).doses[0].status == "checking"
    brain.strips = [RuntimeError("x"), StripRead(readable=True, brand="Telma", strength="40")]
    assert (await svc.strip(call.id, b"\x89PNG\r\n\x1a\n")).result == "not_sure"
    for bad in (b"GIF89a", b""):
        with pytest.raises(ServiceError) as e:
            await svc.strip(call.id, bad)
        assert e.value.status == 415
    await task
    await svc.wait_idle()
    assert svc.call(call.id).doses[0].status == "unsure"
    with pytest.raises(ServiceError) as e:
        await svc.strip(call.id, JPEG)
    assert e.value.status == 409


async def _slow_audio():
    yield b"\0\0"
    await asyncio.sleep(0.1)


# ---- calls, no answer, scheduler ----
def test_start_call_rules():
    svc, _ = make_service()
    c = svc.start_call()
    assert c.slot == "08:00" and c.state == "ringing" and [d.name for d in c.doses] == ["Telma 40"]
    with pytest.raises(ServiceError) as e:
        svc.start_call()
    assert e.value.status == 409
    empty = Service(Store(":memory:"), FakeBrain(), clock=lambda: NOW)
    with pytest.raises(ServiceError):
        empty.start_call()


def test_no_answer_sequence_demo_and_schedule():
    svc, _ = make_service()
    c1 = svc.start_call()
    svc.no_answer(c1.id)
    c2 = [c for c in svc._calls() if c.state == "ringing"][0]
    assert c2.attempt == 2
    svc.no_answer(c2.id)
    notes = svc._notes()
    assert len(notes) == 1 and notes[0].text == "She did not answer two calls." and notes[0].level == "watch"
    assert not any(c.state == "ringing" for c in svc._calls())
    with pytest.raises(ServiceError):
        svc.no_answer(c2.id)

    clock = {"now": NOW}
    svc2 = Service(Store(":memory:"), FakeBrain(), clock=lambda: clock["now"])
    svc2.store.put("plan", "plan", PLAN)
    svc2.tick()
    first = svc2._calls()[0]
    assert first.source == "schedule" and first.attempt == 1
    svc2.tick()
    assert len(svc2._calls()) == 1                           # one call per slot per day
    svc2.no_answer(first.id)
    assert len(svc2._calls()) == 1                           # retry waits 10 minutes
    clock["now"] = NOW.replace(minute=11)
    svc2.tick()
    assert [c.attempt for c in svc2._calls() if c.state == "ringing"] == [2]


def test_tick_ignores_old_slots_and_non_medicine():
    svc, _ = make_service()
    svc.clock = lambda: NOW.replace(hour=14)
    svc.tick()
    assert svc._calls() == []


async def test_done_request_told_to_parent_once():
    seen = {}

    async def run(call, ctx, audio_in, out, hooks):
        seen["done"] = list(ctx.done_requests)
        seen["facts"] = list(ctx.recent_facts)
        await drain(audio_in)
    svc, _ = make_service(run)
    svc._make_note(None, "request", "Call the plumber", "", False)
    nid = svc._notes()[0].id
    svc.mark_done(nid)
    await run_call(svc, audio(b"\0\0"))
    assert seen["done"] == ["Call the plumber"] and svc.store.get("note", nid, type(svc._notes()[0])).told_parent
    await run_call(svc, audio(b"\0\0"), slot="20:00")
    assert seen["done"] == []


# ---- chat and plan ----
async def test_chat_draft_questions_and_confirm_by_yes():
    svc, brain = make_service()
    svc.store.clear()
    brain.plan = Plan(items=[PlanItem(id="zz", kind="medicine", name="Telma", time="08:00")])
    s = await svc.chat("Amma takes Telma at 8")
    assert s.draft.questions and "strength" in s.chat[-1].text and s.chat[-1].kind == "text"
    assert s.draft.items[0].id and s.draft.items[0].id != ""
    first_id = s.draft.items[0].id
    s = await svc.chat("yes")                               # questions remain: not confirmed
    assert s.plan is None and brain.draft_calls == 1
    with pytest.raises(ServiceError) as e:
        svc.confirm_plan()
    assert e.value.status == 409
    brain.plan = Plan(items=[PlanItem(id=first_id, kind="medicine", name="Telma", strength="40", time="08:00")])
    s = await svc.chat("it is 40")
    assert s.draft.items[0].id == first_id and s.draft.questions == []
    assert s.chat[-1].kind == "plan_draft" and s.chat[-1].text == "Here is the plan. Is this right?"
    s = await svc.chat("haan, theek hai")
    assert s.plan and s.plan.items[0].id == first_id and s.draft is None and brain.draft_calls == 2
    assert (await svc.chat("yes but make it 9")) .draft is not None      # not a bare yes


async def test_chat_brain_failure_is_plain():
    svc, brain = make_service()

    async def bad(text, current):
        raise RuntimeError("nope")
    brain.draft_plan = bad
    s = await svc.chat("hi")
    assert s.chat[-1].role == "helper" and "try again" in s.chat[-1].text


def test_mark_done_unknown_404():
    svc, _ = make_service()
    with pytest.raises(ServiceError) as e:
        svc.mark_done("nope")
    assert e.value.status == 404


# ---- weekly and reset ----
def test_weekly_and_reset_week(tmp_path):
    sample = {
        "plan": PLAN.model_dump(),
        "calls": [{"id": "c1", "slot": "08:00", "state": "done", "source": "demo",
                   "started_at": "D-1T08:02:00",
                   "doses": [{"item_id": "t", "name": "Telma 40", "status": "taken"},
                             {"item_id": "m", "name": "Metformin 500", "status": "unsure"},
                             {"item_id": "w", "name": "x", "status": "checking"}]},
                  {"id": "c0", "slot": "08:00", "state": "done", "source": "demo",
                   "started_at": "D-9T08:02:00",
                   "doses": [{"item_id": "t", "name": "Telma 40", "status": "taken"}]}],
        "notes": [{"id": "n1", "kind": "happy", "text": "Met her friend", "at": "D-2T10:00:00"},
                  {"id": "n2", "kind": "feeling", "text": "Secret", "private": True, "at": "D-2T10:05:00+05:30"},
                  {"id": "n3", "kind": "health", "text": "Knee pain", "level": "watch", "at": "D-1T09:00:00"}]}
    path = tmp_path / "week.json"
    path.write_text(json.dumps(sample))
    svc, _ = make_service(sample_path=path)
    s = svc.reset("week")
    assert s.plan and len(s.calls) == 2 and s.weekly is None
    assert s.calls[0].started_at == "2026-12-12T08:02:00+05:30"
    assert {n.text for n in s.notes} == {"Met her friend", "Knee pain"}
    w = svc.show_weekly().weekly
    assert (w.doses_taken, w.doses_total, w.doses_unsure) == (1, 2, 1)
    assert "Met her friend." in w.highlights and "Knee pain." in w.watch
    assert w.ask_her == "Ask her about this: Knee pain."
    assert "Secret" not in w.model_dump_json()
    empty = svc.reset("empty")
    assert empty.plan is None and empty.calls == [] and empty.weekly is None
    missing, _ = make_service(sample_path=tmp_path / "nope.json")
    assert missing.reset("week").calls == []


def test_store_survives_restart(tmp_path):
    p = tmp_path / "x" / "db.sqlite"
    s1 = Service(Store(p), FakeBrain(), clock=lambda: NOW)
    s1.store.put("plan", "plan", PLAN)
    s1.start_call()
    s2 = Service(Store(p), FakeBrain(), clock=lambda: NOW)
    assert s2.state().plan and len(s2.state().calls) == 1
