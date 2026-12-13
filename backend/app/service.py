"""The flow: plan chat, calls, notes, second listener, weekly. Ordinary code decides."""
from __future__ import annotations
import asyncio
import io
import json
import logging
import re
import uuid
import wave
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import rules
from .models import (AppState, Call, Caption, ChatMessage, Dose, Family, Heard, Note, NoteKind,
                     Plan, PlanItem, StripOutcome, StripRead, Weekly)
from .voice_types import CallContext

log = logging.getLogger("theek_hai")
IST = ZoneInfo("Asia/Kolkata")
OPEN_STATES = ("ringing", "live", "checking")
RING_FOR = timedelta(seconds=90)
AUDIO_CAP = 15 * 60 * 16000 * 2          # 15 minutes of PCM16 at 16 kHz
SAMPLE_WEEK = Path(__file__).with_name("sample_week.json")
YES_WORDS = {"yes", "haan", "han", "ha", "ok", "okay", "theek", "thik", "hai", "start", "confirm",
             "sahi", "correct", "yep", "yeah", "sure", "please", "go", "ahead", "it", "is", "right",
             "karo", "kar", "do"}
YES_STRONG = {"yes", "haan", "han", "ok", "okay", "theek", "thik", "yep", "yeah", "sure",
              "confirm", "sahi", "correct", "start"}


class ServiceError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def is_bare_yes(text: str) -> bool:
    words = re.findall(r"[a-z]+", text.lower())
    return bool(words) and all(w in YES_WORDS for w in words) and any(w in YES_STRONG for w in words)


def dose_name(item: PlanItem) -> str:
    return " ".join(p for p in (item.name, item.strength, item.suffix) if p)


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else text + "."


def _clock(hhmm: str) -> str:
    h, m = (int(x) for x in hhmm.split(":"))
    return f"{h % 12 or 12}:{m:02d} {'pm' if h >= 12 else 'am'}"


def _wav(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm)
    return buf.getvalue()


class _Runtime:
    """In-memory state of one open call. Audio lives only here."""
    def __init__(self, out):
        self.out = out
        self.audio = bytearray()
        self.queue: asyncio.Queue = asyncio.Queue()
        self.urgent_raised = False
        self.strip_queue: list[StripOutcome] = []
        self.told_ids: list[str] = []
        self.failed = False
        self.went_live = False

    async def iter_audio(self):
        while (chunk := await self.queue.get()) is not None:
            yield chunk


class _Hooks:
    """CallHooks for one call."""
    def __init__(self, service: "Service", call_id: str, out):
        self.s, self.call_id, self.out = service, call_id, out

    async def record_live_dose(self, item_id, status, quote):
        self.s.record_live_dose(self.call_id, item_id, status, quote)

    async def add_note(self, kind, text, quote, private):
        self.s.add_note(self.call_id, kind, text, quote, private)

    async def raise_urgent(self, text, quote):
        await self.s.raise_urgent(self.call_id, text, quote)

    async def caption(self, id, who, text, final):
        await self.s.caption(self.call_id, id, who, text, final)

    async def show_strip(self):
        await self.s.send(self.call_id, {"type": "show_strip"})

    def next_strip_outcome(self):
        rt = self.s._rt.get(self.call_id)
        return rt.strip_queue.pop(0) if rt and rt.strip_queue else None


class Service:
    def __init__(self, store, brain, clock=None, run_call=None, mode="rehearsal",
                 ready=(True, ""), retry_minutes=10, sample_path=None, grace_seconds=2.0):
        self.store, self.brain = store, brain
        self.clock = clock or (lambda: datetime.now(IST))
        self.run_call = run_call
        self.mode, self.ready, self.ready_message = mode, ready[0], ready[1]
        self.retry_minutes = retry_minutes
        self.sample_path = Path(sample_path) if sample_path else SAMPLE_WEEK
        self.grace_seconds = grace_seconds
        self._rt: dict[str, _Runtime] = {}
        self._tasks: set[asyncio.Task] = set()
        self._subs: set[asyncio.Queue] = set()

    # ---- plumbing ----
    def now(self) -> datetime:
        return self.clock()

    def iso(self) -> str:
        return self.now().isoformat(timespec="seconds")

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1)     # one pending "changed" is enough
        self._subs.add(q)
        return q

    def recover(self) -> None:
        """After a restart no call can still be running, so close any that look open."""
        for call in self._calls():
            if call.state == "ringing":
                call.state, call.ended_at, call.summary = "no_answer", self.iso(), "She did not answer."
                self._save_call(call)
            elif call.state in OPEN_STATES:
                self._force_done(call.id)
                done = self.call(call.id)
                done.summary = self._summary(done)
                self._save_call(done)

    def unsubscribe(self, q) -> None:
        self._subs.discard(q)

    def changed(self) -> None:
        for q in self._subs:
            try:
                q.put_nowait({"type": "changed"})
            except asyncio.QueueFull:
                pass

    def spawn(self, coro) -> asyncio.Task:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def wait_idle(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def _family(self) -> Family:
        return self.store.get("family", "family", Family) or Family()

    def _plan(self) -> Plan | None:
        return self.store.get("plan", "plan", Plan)

    def _draft(self) -> Plan | None:
        return self.store.get("draft", "draft", Plan)

    def _calls(self) -> list[Call]:
        return self.store.all("call", Call)

    def _notes(self) -> list[Note]:
        return self.store.all("note", Note)

    def call(self, call_id: str) -> Call | None:
        return self.store.get("call", call_id, Call)

    def _save_call(self, call: Call) -> None:
        self.store.put("call", call.id, call)
        self.changed()

    def _say(self, role, text, kind="text") -> None:
        msg = ChatMessage(id=_uid("m"), role=role, text=text, kind=kind, at=self.iso())
        self.store.put("chat", msg.id, msg)

    def _require_ready(self) -> None:
        if self.mode == "live" and not self.ready:
            raise ServiceError(503, self.ready_message or "Live voice is not set up yet.")

    # ---- state for the child's screen ----
    def state(self) -> AppState:
        notes = sorted(reversed(self._notes()), key=lambda n: n.at, reverse=True)
        hidden_call_ids = {n.call_id for n in notes if n.call_id and not rules.visible_to_child(n)}
        open_call_ids = {c.id for c in self._calls() if c.state in OPEN_STATES}
        calls = []
        for c in sorted(reversed(self._calls()), key=lambda c: c.started_at, reverse=True):
            # Captions would reveal a private remark. While a call is running we can't know yet,
            # so the child sees captions only once the call is finished.
            if (c.id in hidden_call_ids or c.state != "done"
                    or any(cap.who == "amma" and rules.asks_privacy(cap.text) for cap in c.captions)):
                c = c.model_copy(update={"captions": []})
            calls.append(c)
        return AppState(
            mode=self.mode, ready=self.ready if self.mode == "live" else True,
            ready_message=self.ready_message, family=self._family(),
            plan=self._plan(), draft=self._draft(),
            chat=self.store.all("chat", ChatMessage), calls=calls,
            # Until the call ends she can still say "don't tell him", so only emergencies go at once.
            notes=[n for n in notes if rules.visible_to_child(n)
                   and (n.kind == "urgent" or n.call_id not in open_call_ids)],
            weekly=self.weekly() if self.store.get("weekly", "weekly") else None)

    # ---- plan chat ----
    async def chat(self, text: str) -> AppState:
        self._require_ready()
        self._say("child", text)
        draft, plan = self._draft(), self._plan()
        if draft and is_bare_yes(text):
            if draft.questions:
                self._ask(draft)
            else:
                self._confirm(draft)
            self.changed()
            return self.state()
        try:
            new = await self.brain.draft_plan(text, draft or plan)
        except Exception as e:
            log.warning("draft_plan failed: %s", type(e).__name__)
            self._say("helper", "Sorry, I could not read that just now. Please try again.")
            self.changed()
            return self.state()
        known = {i.id for i in (draft or plan or Plan()).items if i.id}
        seen: set[str] = set()
        for item in new.items:
            if not item.id or item.id not in known or item.id in seen:
                item.id = _uid("i")
            seen.add(item.id)
        new.questions = rules.missing_questions(new)
        self.store.put("draft", "draft", new)
        if new.questions:
            self._ask(new)
        else:
            self._say("helper", "Here is the plan. Is this right?", "plan_draft")
        self.changed()
        return self.state()

    def _ask(self, plan: Plan) -> None:
        lines = " ".join(f"({n}) {q}" for n, q in enumerate(plan.questions, 1))
        self._say("helper", f"Thanks. I need a few details first. {lines}")

    def _confirm(self, draft: Plan) -> None:
        draft.questions = []
        self.store.put("plan", "plan", draft)
        self.store.delete("draft", "draft")
        times = sorted({i.time for i in draft.items if i.kind == "medicine" and i.time})
        self._say("helper", f"Saved. I will call {self._family().parent_name} at {' and '.join(_clock(t) for t in times)}.")

    def confirm_plan(self) -> AppState:
        draft = self._draft()
        if draft is None:
            raise ServiceError(409, "There is no plan waiting to be confirmed.")
        if draft.questions:
            raise ServiceError(409, "Please answer the open questions first.")
        self._confirm(draft)
        self.changed()
        return self.state()

    def mark_done(self, note_id: str) -> AppState:
        note = self.store.get("note", note_id, Note)
        if note is None:
            raise ServiceError(404, "I could not find that note.")
        note.status = "done"
        self.store.put("note", note.id, note)
        self.changed()
        return self.state()

    # ---- calls ----
    def _open_call(self) -> bool:
        return any(c.state in OPEN_STATES for c in self._calls())

    def _new_call(self, slot: str, source: str, attempt: int = 1) -> Call:
        plan = self._plan() or Plan()
        doses = [Dose(item_id=i.id, name=dose_name(i), time=i.time) for i in rules.due_items(plan, slot)]
        call = Call(id=_uid("c"), slot=slot, attempt=attempt, source=source,
                    started_at=self.iso(), doses=doses)
        self._save_call(call)
        return call

    def start_call(self, slot: str | None = None, source: str = "demo", attempt: int = 1) -> Call:
        plan = self._plan()
        times = sorted({i.time for i in (plan.items if plan else []) if i.kind == "medicine" and i.time})
        if not times:
            raise ServiceError(409, "Please confirm a plan with a medicine first.")
        if self._open_call():
            raise ServiceError(409, "A call is already in progress.")
        slot = slot or times[0]
        if slot not in times:
            raise ServiceError(409, "There is no medicine at that time.")
        return self._new_call(slot, source, attempt)

    def no_answer(self, call_id: str) -> AppState:
        call = self.call(call_id)
        if call is None:
            raise ServiceError(404, "I could not find that call.")
        if call.state != "ringing":
            raise ServiceError(409, "That call is not ringing.")
        call.state, call.ended_at, call.summary = "no_answer", self.iso(), "She did not answer."
        self._save_call(call)
        if call.attempt == 1:
            if call.source == "schedule":
                due = (self.now() + timedelta(minutes=self.retry_minutes)).isoformat(timespec="seconds")
                self.store.put("retry", "retry", {"slot": call.slot, "due": due})
            else:
                self._new_call(call.slot, call.source, attempt=2)
        else:
            self._make_note(None, "plan", "She did not answer two calls.", "", False, level="watch")
        self.changed()
        return self.state()

    def tick(self) -> None:
        """Called every 20 s: start scheduled calls and due retries. Never starts two calls at once."""
        now = self.now()
        for c in self._calls():
            if c.state == "ringing" and now - datetime.fromisoformat(c.started_at) > RING_FOR:
                self.no_answer(c.id)
                return
        retry = self.store.get("retry", "retry")
        if retry and not self._open_call() and now >= datetime.fromisoformat(retry["due"]):
            self.store.delete("retry", "retry")
            self._new_call(retry["slot"], "schedule", attempt=2)
            return
        plan = self._plan()
        if not plan or self._open_call():
            return
        today = now.date().isoformat()
        for slot in sorted({i.time for i in plan.items if i.kind == "medicine" and i.time}):
            slot_time = datetime.fromisoformat(f"{today}T{slot}:00{now.isoformat()[-6:]}")
            if not (timedelta(0) <= now - slot_time < timedelta(minutes=5)):
                continue
            if any(c.slot == slot and c.started_at.startswith(today) for c in self._calls()):
                continue
            self._new_call(slot, "schedule")
            return

    def _talk_about(self, plan: Plan) -> list[PlanItem]:
        """A few things per call, taking turns, so it stays a chat and not a checklist. News always goes in."""
        turn = sum(c.state == "done" for c in self._calls())
        picked = [i for i in plan.items if rules.is_news(i)]
        for kind in ("meal", "activity", "topic"):
            some = [i for i in plan.items if i.kind == kind and not rules.is_news(i)]
            if some:
                picked.append(some[turn % len(some)])
        return picked

    def _context(self, call: Call, rt: _Runtime) -> CallContext:
        plan = self._plan() or Plan()
        notes = self._notes()
        pending = [n for n in notes if n.kind == "request" and n.status == "done" and not n.told_parent]
        rt.told_ids = [n.id for n in pending]
        week_ago = self.now() - timedelta(days=7)
        recent = [n for n in sorted(notes, key=lambda n: n.at, reverse=True)
                  if datetime.fromisoformat(n.at) >= week_ago][:5]
        return CallContext(
            family=self._family(), slot=call.slot, due=rules.due_items(plan, call.slot),
            other_items=self._talk_about(plan),
            done_requests=[n.text for n in pending],
            recent_facts=[n.text[:120] for n in recent], attempt=call.attempt)

    # ---- hooks' work ----
    def record_live_dose(self, call_id: str, item_id: str, status: Heard, quote: str = "") -> None:
        call = self.call(call_id)
        dose = next((d for d in call.doses if d.item_id == item_id), None) if call else None
        if dose is None:
            return
        dose.live, dose.quote = status, quote
        self._save_call(call)

    def _make_note(self, call_id, kind: NoteKind, text, quote, private, level=None) -> Note:
        note = Note(id=_uid("n"), call_id=call_id, kind=kind, text=text, quote=quote,
                    private=private, at=self.iso())
        note.level = level or rules.note_level(note, self._notes())
        self.store.put("note", note.id, note)
        self.changed()
        return note

    def add_note(self, call_id: str, kind: NoteKind, text: str, quote: str = "", private: bool = False) -> None:
        if kind == "urgent":
            rt = self._rt.get(call_id)
            if rt and rt.urgent_raised:
                return
            if rt:
                rt.urgent_raised = True
        self._make_note(call_id, kind, text, quote, private)

    async def raise_urgent(self, call_id: str, text: str, quote: str = "") -> None:
        rt = self._rt.get(call_id)
        if rt is None or rt.urgent_raised:
            return
        rt.urgent_raised = True
        self._make_note(call_id, "urgent", text, quote, False)
        await self.send(call_id, {"type": "urgent", "text": text})

    async def send(self, call_id: str, message: dict) -> None:
        rt = self._rt.get(call_id)
        if rt:
            try:
                await rt.out.send(message)
            except Exception:
                pass

    async def caption(self, call_id: str, cid: str, who: str, text: str, final: bool) -> None:
        await self.send(call_id, {"type": "caption", "id": cid, "who": who, "text": text, "final": final})
        if who == "amma":
            phrase = rules.urgent_phrase(text)
            if phrase:
                await self.raise_urgent(call_id, "She may need help right now. Please call her.", text)
        if final:
            call = self.call(call_id)
            if call:
                cap = Caption(id=cid, who=who, text=text, at=self.iso())
                call.captions = [c for c in call.captions if c.id != cid] + [cap]
                self._save_call(call)
                self.spawn(self._add_english(call_id, cid, text))

    async def _add_english(self, call_id: str, cid: str, text: str) -> None:
        try:
            english = await self.brain.to_english(text)
        except Exception:
            return
        call = self.call(call_id)
        cap = next((c for c in call.captions if c.id == cid), None) if call else None
        if cap is None:
            return
        cap.english = english
        self._save_call(call)
        await self.send(call_id, {"type": "english", "id": cid, "text": english})

    # ---- the call session ----
    async def handle_call(self, call_id: str, audio_source, out) -> None:
        """Run one call. audio_source yields PCM16 16 kHz and stops on end or disconnect."""
        call = self.call(call_id)
        if call is None or call.state != "ringing" or call_id in self._rt:
            await _try_send(out, {"type": "error", "message": "This call cannot be opened."})
            return
        rt = self._rt[call_id] = _Runtime(out)
        if not self.ready and self.mode == "live":
            await _try_send(out, {"type": "error", "message": self.ready_message or "Live voice is not set up yet."})
            await self._close(call_id)
            return
        call.state = "live"
        rt.went_live = True
        self._save_call(call)
        task = self.spawn(self._session(call_id, rt, audio_source, out))
        await asyncio.shield(task)              # a dropped socket cancels only this wait

    async def _session(self, call_id: str, rt: _Runtime, audio_source, out) -> None:
        pump = asyncio.ensure_future(self._pump(audio_source, rt))
        runner = None
        try:
            call = self.call(call_id)
            runner = asyncio.ensure_future(
                self.run_call(call, self._context(call, rt), rt.iter_audio(), out, _Hooks(self, call_id, out)))
            await asyncio.wait({runner, pump}, return_when=asyncio.FIRST_COMPLETED)
            if not runner.done():                # Amma ended or the line dropped
                await asyncio.wait({runner}, timeout=self.grace_seconds)
                runner.cancel()
            await asyncio.gather(runner, return_exceptions=True)
            if not runner.cancelled() and runner.exception():
                log.warning("call runner failed: %s", type(runner.exception()).__name__)
                rt.failed = True
                await _try_send(out, {"type": "error", "message": "Something went wrong with the call."})
        except Exception as e:
            log.warning("call session failed: %s", type(e).__name__)
            rt.failed = True
        finally:
            pump.cancel()
            await asyncio.gather(pump, return_exceptions=True)
        call = self.call(call_id)
        if call:
            call.state = "checking"
            self._save_call(call)
        await _try_send(out, {"type": "ended"})     # Amma's screen does not wait for the check below
        await self._close(call_id)

    async def _pump(self, source, rt: _Runtime) -> None:
        try:
            async for chunk in source:
                if len(rt.audio) < AUDIO_CAP:
                    rt.audio.extend(chunk)
                rt.queue.put_nowait(chunk)
        except Exception:
            pass
        finally:
            rt.queue.put_nowait(None)

    async def _close(self, call_id: str) -> None:
        """Finish and save, whatever happened. Then delete the audio."""
        rt = self._rt.get(call_id)
        try:
            wav = _wav(bytes(rt.audio)) if rt and rt.audio else None
            await self.finish_call(call_id, wav)
            if rt and rt.went_live and not rt.failed:
                for nid in rt.told_ids:
                    note = self.store.get("note", nid, Note)
                    if note:
                        note.told_parent = True
                        self.store.put("note", note.id, note)
                self._drop_shared_news(call_id)
        except Exception as e:
            log.warning("finish_call failed: %s", type(e).__name__)
            self._force_done(call_id)
        finally:
            if rt:
                rt.audio.clear()
            self._rt.pop(call_id, None)
            self.changed()

    def _drop_shared_news(self, call_id: str) -> None:
        """News is told once. A call cut off after the greeting does not count."""
        call, plan = self.call(call_id), self._plan()
        if call and plan and sum(c.who == "helper" for c in call.captions) >= 3:
            keep = [i for i in plan.items if not rules.is_news(i)]
            if len(keep) != len(plan.items):
                plan.items = keep
                self.store.put("plan", "plan", plan)

    def _force_done(self, call_id: str) -> None:
        call = self.call(call_id)
        if call and call.state != "done":
            call.state, call.ended_at = "done", self.iso()
            for d in call.doses:
                d.status = rules.dose_status(d.live, d.second)
            self._save_call(call)

    async def finish_call(self, call_id: str, wav: bytes | None) -> Call:
        call = self.call(call_id)
        if call is None:
            raise ServiceError(404, "I could not find that call.")
        call.state = "checking"
        self._save_call(call)
        plan = self._plan() or Plan()
        items = [i for i in plan.items if i.id in {d.item_id for d in call.doses}]
        second = None
        if wav or self.mode == "rehearsal":
            # The recording holds only her side. Pass the questions she was asked, never the
            # helper's statements, so the second listener can't copy the first one's conclusion.
            asked = [c.text for c in call.captions if c.who == "helper" and "?" in c.text]
            try:
                second = await self.brain.listen_again(wav or b"", items, asked)
            except Exception as e:
                log.warning("second listener failed: %s", type(e).__name__)
        call = self.call(call_id) or call
        heard = {h.item_id: h for h in second.doses} if second else {}
        her_lines = [c.text for c in call.captions if c.who == "amma"]
        for n in self._notes():
            if n.call_id == call_id and n.quote and not rules.said_by_her(n.quote, her_lines):
                n.quote = ""
                self.store.put("note", n.id, n)
        for d in call.doses:
            h = heard.get(d.item_id)
            d.second = h.status if h else None
            # The child reads this as her words, so the live model's version must match what she said.
            # The second listener heard only her side of the call.
            if not rules.said_by_her(d.quote, her_lines):
                d.quote = h.quote if h else ""
            d.status = rules.dose_status(d.live, d.second)
        if second:
            self._merge_notes(call_id, second.notes)
        call.summary = self._summary(call)
        call.state, call.ended_at = "done", self.iso()
        self._save_call(call)
        return call

    def _merge_notes(self, call_id: str, heard_notes) -> None:
        rt = self._rt.get(call_id)
        for hn in heard_notes:
            mine = [n for n in self._notes() if n.call_id == call_id and n.kind == hn.kind]
            if hn.kind == "urgent":
                if not (rt and rt.urgent_raised) and not mine:
                    self._make_note(call_id, "urgent", hn.text, hn.quote, False)
                    if rt:
                        rt.urgent_raised = True
                continue
            cross = [n for n in self._notes() if n.call_id == call_id and n.kind not in (hn.kind, "urgent")
                     and rules.same_news_any_kind(n.text, hn.text)]
            if cross:
                private = hn.private or any(n.private for n in cross)
                if hn.kind != "request":            # already saved under another heading
                    for n in cross:
                        n.private = private
                        self.store.put("note", n.id, n)
                    continue
                for n in cross:                     # a request is more useful: the child can tick it off
                    if n.kind != "low_medicine":
                        self.store.delete("note", n.id)
                hn.private = private
            same = [n for n in mine if rules.same_news(n.text, n.quote, hn.text, hn.quote)]
            for n in mine:
                # When in doubt keep it private: the two listeners may word one secret differently.
                n.private = n.private or hn.private
                if n in same and not n.quote:
                    n.quote = hn.quote
                self.store.put("note", n.id, n)
            if not same:
                self._make_note(call_id, hn.kind, hn.text, hn.quote, hn.private or any(n.private for n in mine))

    def _summary(self, call: Call) -> str:
        parts = []
        for d in call.doses:
            parts.append({
                "taken": f"She said she took {d.name}.",
                "missed": f"She has not taken {d.name}.",
                "later": f"She said she will take {d.name} later.",
            }.get(d.status, f"Not sure about {d.name}. Please check with her."))
        for n in sorted((n for n in self._notes() if n.call_id == call.id), key=lambda n: n.at):
            if rules.visible_to_child(n):
                parts.append(_sentence(n.text))
        return " ".join(parts)

    # ---- strip ----
    async def strip(self, call_id: str, photo: bytes) -> StripOutcome:
        rt = self._rt.get(call_id)
        call = self.call(call_id)
        if rt is None or call is None or call.state != "live":
            raise ServiceError(409, "The strip can only be checked during a call.")
        if len(photo) > 8 * 1024 * 1024:
            raise ServiceError(413, "That photo is too big. Please try a smaller one.")
        if not (photo.startswith(b"\xff\xd8\xff") or photo.startswith(b"\x89PNG\r\n\x1a\n")):
            raise ServiceError(415, "Please send a JPEG or PNG photo.")
        a, b = await asyncio.gather(self._read(photo), self._read(photo))
        plan = self._plan() or Plan()
        due = [i for i in plan.items if i.id in {d.item_id for d in call.doses}]
        outcome = rules.compare_strip(a, b, due, plan, self._family().child_name)
        call = self.call(call_id) or call
        call.strip = outcome
        self._save_call(call)
        rt.strip_queue.append(outcome)
        await self.send(call_id, {"type": "strip_result", "outcome": outcome.model_dump()})
        return outcome

    async def _read(self, photo: bytes) -> StripRead:
        try:
            return await self.brain.read_strip(photo)
        except Exception as e:
            log.warning("read_strip failed: %s", type(e).__name__)
            return StripRead()

    # ---- weekly ----
    def show_weekly(self) -> AppState:
        self.store.put("weekly", "weekly", {"on": True})
        self.changed()
        return self.state()

    def weekly(self) -> Weekly:
        cutoff = self.now() - timedelta(days=7)
        calls = [c for c in self._calls() if datetime.fromisoformat(c.started_at) >= cutoff]
        doses = [d for c in calls for d in c.doses if d.status != "checking"]
        taken = sum(d.status == "taken" for d in doses)
        unsure = sum(d.status == "unsure" for d in doses)
        notes = sorted((n for n in self._notes() if datetime.fromisoformat(n.at) >= cutoff
                        and rules.visible_to_child(n)), key=lambda n: n.at, reverse=True)
        highlights = [_sentence(n.text) for n in notes if n.kind == "happy"][:3]
        watch = [_sentence(n.text) for n in notes if n.level in ("watch", "urgent")]
        if unsure:
            watch.append(f"{unsure} {'dose' if unsure == 1 else 'doses'} could not be confirmed.")
        newest = next((n for n in notes if n.kind in ("happy", "health")), None)
        ask = f"Ask her about this: {_sentence(newest.text)}" if newest else ""
        return Weekly(title=f"{self._family().parent_name}'s week", doses_taken=taken,
                      doses_total=len(doses), doses_unsure=unsure,
                      highlights=highlights, watch=list(dict.fromkeys(watch))[:5], ask_her=ask)

    # ---- reset ----
    def reset(self, seed: str = "empty") -> AppState:
        if self._rt:
            raise ServiceError(409, "Please end the call first.")
        self.store.clear()
        if seed == "week":
            self._load_week()
        self.changed()
        return self.state()

    def _load_week(self) -> None:
        try:
            raw = self.sample_path.read_text(encoding="utf-8")
        except OSError:
            return
        today = self.now().date()

        def day(m):
            stamp = (today - timedelta(days=int(m.group(1)))).isoformat()
            return f"{stamp}T{m.group(2)}{m.group(3) or '+05:30'}"
        raw = re.sub(r"D-(\d+)T(\d\d:\d\d(?::\d\d)?)([+-]\d\d:\d\d|Z)?", day, raw)
        data = json.loads(raw)
        if data.get("plan"):
            self.store.put("plan", "plan", Plan.model_validate(data["plan"]))
        for c in data.get("calls", []):
            call = Call.model_validate(c)
            self.store.put("call", call.id, call)
        for n in data.get("notes", []):
            note = Note.model_validate(n)
            self.store.put("note", note.id, note)


async def _try_send(out, message: dict) -> None:
    try:
        await out.send(message)
    except Exception:
        pass
