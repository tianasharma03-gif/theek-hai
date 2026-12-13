"""Problems found in review. Each test pins one of them."""
from datetime import datetime, timedelta, timezone
import pytest
from app import rules
from app.models import Call, Caption, Dose, HeardDose, Plan, PlanItem, SecondListen
from app.service import Service, ServiceError
from app.store import Store

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 12, 13, 8, 0, tzinfo=IST)


class Brain:
    asked = None
    async def listen_again(self, wav, items, asked=None):
        self.asked = asked
        return SecondListen(doses=[HeardDose(item_id="m", status="taken")])


def make(now=NOW):
    t = {"now": now}
    s = Service(Store(":memory:"), Brain(), clock=lambda: t["now"], mode="live")
    s.store.put("plan", "plan", Plan(items=[PlanItem(id="m", kind="medicine", name="Telma", strength="40", time="08:00")]))
    return s, t


def put(s, state, caps=(), source="schedule", attempt=1):
    s.store.put("call", "c1", Call(id="c1", slot="08:00", state=state, source=source, attempt=attempt, started_at=NOW.isoformat(),
                doses=[Dose(item_id="m", name="Telma 40")],
                captions=[Caption(id=str(i), who=w, text=x, at=NOW.isoformat()) for i, (w, x) in enumerate(caps)]))


@pytest.mark.parametrize("text", ["goli gir gayi", "dawai gir gayi thi", "गोली गिर गई", "चश्मा गिर गया"])
def test_dropped_thing_is_not_an_emergency(text):
    assert rules.urgent_phrase(text) is None


@pytest.mark.parametrize("text", ["main gir gayi", "seene mein bahut dard hai", "सीने में बहुत दर्द है", "मैं गिर गई",
                                  "सांस लेने में तकलीफ है", "বুকে ব্যথা করছে", "আমি পড়ে গেছি"])
def test_real_emergencies(text):
    assert rules.urgent_phrase(text)


def test_captions_hidden_until_done_and_when_she_asks_for_privacy():
    s, _ = make()
    put(s, "live", [("amma", "haan le li")])
    assert s.state().calls[0].captions == []
    put(s, "done", [("amma", "haan le li")])
    assert len(s.state().calls[0].captions) == 1
    put(s, "done", [("amma", "Rohan ko mat batana")])
    assert s.state().calls[0].captions == []
    put(s, "done", [("amma", "रोहन को मत बताना")])
    assert s.state().calls[0].captions == []


def test_restart_closes_open_calls_and_never_marks_taken():
    s, _ = make()
    put(s, "live")
    s.record_live_dose("c1", "m", "taken", "le li")
    s.recover()
    c = s.call("c1")
    assert c.state == "done" and c.doses[0].status == "unsure" and "Not sure" in c.summary
    s.start_call()


def test_unanswered_ring_times_out():
    s, t = make()
    put(s, "ringing")
    t["now"] = NOW + timedelta(seconds=60); s.tick()
    assert s.call("c1").state == "ringing"
    t["now"] = NOW + timedelta(seconds=100); s.tick()
    assert s.call("c1").state == "no_answer"


async def test_second_listener_gets_questions_but_not_conclusions():
    s, _ = make()
    put(s, "live", [("helper", "BP ki goli le li?"), ("amma", "haan"), ("helper", "Achha, aapne le li.")])
    await s.finish_call("c1", b"x")
    assert s.brain.asked == ["BP ki goli le li?"]


def test_reset_refused_during_a_call():
    s, _ = make()
    s._rt["c1"] = object()
    with pytest.raises(ServiceError):
        s.reset("empty")


def test_notes_wait_for_the_end_of_the_call_but_emergencies_do_not():
    s, _ = make()
    put(s, "live")
    s._make_note("c1", "feeling", "She feels lonely", "", False)
    s._make_note("c1", "urgent", "She fell", "", False)
    assert [n.kind for n in s.state().notes] == ["urgent"]
    put(s, "done")
    assert len(s.state().notes) == 2
