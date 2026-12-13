import asyncio
from types import SimpleNamespace as NS

import pytest

from app import voice
from app.config import Settings
from app.models import Call, Family, PlanItem, StripOutcome
from app.rehearsal import run_rehearsal_call
from app.voice import CallError, CallState, LiveEventHandler, build_tools
from app.voice_types import CallContext

DUE = [PlanItem(id="m1", kind="medicine", name="Telma", strength="40", suffix="H", purpose="BP", time="08:00")]


def ctx(**kw):
    return CallContext(family=Family(), slot="08:00", due=DUE, **kw)


class Hooks:
    def __init__(self):
        self.doses, self.notes, self.urgent, self.captions, self.strip_calls = [], [], [], [], 0
        self.outcomes = []

    async def record_live_dose(self, item_id, status, quote): self.doses.append((item_id, status, quote))
    async def add_note(self, kind, text, quote, private): self.notes.append((kind, text, quote, private))
    async def raise_urgent(self, text, quote): self.urgent.append((text, quote))
    async def caption(self, id, who, text, final): self.captions.append((id, who, text, final))
    async def show_strip(self): self.strip_calls += 1
    def next_strip_outcome(self): return self.outcomes.pop(0) if self.outcomes else None


class Out:
    def __init__(self): self.audio_bytes, self.msgs = [], []
    async def audio(self, pcm): self.audio_bytes.append(pcm)
    async def send(self, m): self.msgs.append(m)


def tr(text): return NS(text=text)
def ev(**kw):
    base = dict(content=None, partial=None, turn_complete=None, interrupted=None, error_code=None,
                error_message=None, input_transcription=None, output_transcription=None)
    base.update(kw)
    return NS(**base)


async def stream(events):
    for e in events:
        yield e


def tools():
    h = Hooks()
    return h, {f.__name__: f for f in build_tools(h, ctx(), CallState())}


async def test_record_dose_validation():
    h, t = tools()
    assert await t["record_dose"]("m1", "later", "le lungi") == {"ok": True}
    assert h.doses == [("m1", "later", "le lungi")]
    assert (await t["record_dose"]("zzz", "taken", ""))["ok"] is False
    assert (await t["record_dose"]("m1", "swallowed", ""))["ok"] is False
    assert len(h.doses) == 1


async def test_take_note_and_alert_validation():
    h, t = tools()
    assert (await t["take_note"]("health", "Felt dizzy", "chakkar", True))["ok"]
    assert h.notes == [("health", "Felt dizzy", "chakkar", True)]
    assert (await t["take_note"]("urgent", "x", "", False))["ok"] is False
    assert (await t["take_note"]("food", "  ", "", False))["ok"] is False
    assert (await t["alert_family"]("She fell", "main gir gayi"))["ok"]
    assert h.urgent == [("She fell", "main gir gayi")]
    assert (await t["alert_family"]("", ""))["ok"] is False
    assert (await t["show_strip_button"]())["ok"] and h.strip_calls == 1


async def test_tool_survives_hook_failure():
    h, t = tools()

    async def bad(*a):
        raise RuntimeError("secret")

    h.record_live_dose = bad
    r = await t["record_dose"]("m1", "taken", "")
    assert r["ok"] is False and "secret" not in str(r)


async def test_transcript_accumulation_and_no_duplicate():
    h, o = Hooks(), Out()
    await LiveEventHandler(o, h).run(stream([
        ev(input_transcription=tr("haan "), partial=True),
        ev(input_transcription=tr("beta"), partial=True),
        ev(input_transcription=tr("haan beta"), partial=False),
        ev(input_transcription=tr("haan beta"), partial=False),       # repeat of the final
        ev(output_transcription=tr("Bahut "), partial=True),
        ev(output_transcription=tr("accha"), partial=True),
        ev(output_transcription=tr("Bahut accha"), partial=False),
    ]))
    amma = [c for c in h.captions if c[1] == "amma"]
    assert [c[2] for c in amma] == ["haan ", "haan beta", "haan beta"]
    assert len({c[0] for c in amma}) == 1 and sum(1 for c in amma if c[3]) == 1
    helper = [c for c in h.captions if c[1] == "helper"]
    assert helper[-1][2:] == ("Bahut accha", True) and len({c[0] for c in helper}) == 1


async def test_audio_and_interrupted():
    h, o = Hooks(), Out()
    part = NS(inline_data=NS(data=b"\x01\x02", mime_type="audio/pcm;rate=24000"))
    await LiveEventHandler(o, h).run(stream([
        ev(content=NS(parts=[part])),
        ev(output_transcription=tr("Namaste"), partial=True),
        ev(interrupted=True),
    ]))
    assert o.audio_bytes == [b"\x01\x02"]
    assert {"type": "interrupted"} in o.msgs
    assert h.captions[-1] == ("h1", "helper", "Namaste", True)


async def test_error_event_raises_plain():
    with pytest.raises(CallError) as e:
        await LiveEventHandler(Out(), Hooks()).run(stream([ev(error_code="500", error_message="secret trace")]))
    assert "secret" not in str(e.value)


async def test_end_call_stops_at_turn_complete():
    h, o, state = Hooks(), Out(), CallState()
    seen = []

    async def events():
        yield ev(output_transcription=tr("Namaste"), partial=True)
        state.end_requested = True
        yield ev(turn_complete=True)
        seen.append("after")
        yield ev(output_transcription=tr("never"), partial=True)

    await LiveEventHandler(o, h, state).run(events())
    assert seen == []
    assert h.captions[-1][3] is True


async def test_end_call_tool_sets_state():
    state = CallState()
    t = {f.__name__: f for f in build_tools(Hooks(), ctx(), state)}
    assert await t["end_call"]() == {"ok": True}
    assert state.end_requested and state.end_event.is_set()


async def test_strip_line_injection():
    h = Hooks()
    h.outcomes.append(StripOutcome(result="matches", say="Haan, yeh aapki abhi wali goli se milti hai.", english="ok"))
    sent = []
    task = asyncio.create_task(voice.strip_poller(h, NS(send_content=lambda c: sent.append(c)), interval=0.01))
    await asyncio.sleep(0.05)
    task.cancel()
    assert len(sent) == 1
    text = sent[0].parts[0].text
    assert "Haan, yeh aapki abhi wali goli se milti hai." in text and "nothing more about the tablet" in text


def test_real_agent_runner_runconfig_build():
    from google.adk import Runner
    from google.adk.sessions import InMemorySessionService

    s = Settings(voice_mode="live", project="p")
    agent = voice.build_agent(ctx(), Hooks(), CallState(), s)
    Runner(app_name="t", agent=agent, session_service=InMemorySessionService())
    rc = voice.build_run_config(s)
    assert rc.realtime_input_config.automatic_activity_detection.silence_duration_ms == 900
    assert {t.__name__ for t in agent.tools} == {"record_dose", "take_note", "show_strip_button", "alert_family", "end_call"}


def test_instruction_text():
    text = voice.build_instruction(ctx(done_requests=["Rohan ne TV recharge kar diya"], recent_facts=["knee pain"]))
    assert "{" not in text and "}" not in text          # ADK would treat braces as state variables
    for needle in ("le lungi", "112", "Neeche bade button ko dabaiye aur strip dikhaiye", "Rohan se poochna",
                   "keep_private true", "Mummyji", "TV recharge", "item_id m1"):
        assert needle in text


def test_tool_schemas_build():
    from google.adk.tools import FunctionTool

    for f in build_tools(Hooks(), ctx(), CallState()):
        decl = FunctionTool(f)._get_declaration()
        assert decl is not None and decl.name == f.__name__


async def test_rehearsal_calls_hooks_and_ends():
    h, o = Hooks(), Out()
    h.outcomes.append(StripOutcome(result="matches", say="Haan, milti hai.", english="ok"))

    async def mic():
        await asyncio.sleep(5)
        yield b""

    await run_rehearsal_call(Call(id="c", slot="08:00", started_at="x"), ctx(), mic(), o, h, delay=0.01)
    assert h.doses == [("m1", "taken", "Haan beta, le li")]
    assert any(n[0] == "health" and "dizzy" in n[1] for n in h.notes)
    assert h.strip_calls == 1
    assert any(c[2] == "Haan, milti hai." for c in h.captions)
    assert h.captions[-1][1] == "helper"


async def test_rehearsal_stops_when_audio_ends():
    h, o = Hooks(), Out()

    async def mic():
        return
        yield b""

    await asyncio.wait_for(run_rehearsal_call(Call(id="c", slot="08:00", started_at="x"), ctx(), mic(), o, h, delay=0.2), 2)
    assert h.doses == []
