"""Problems found in the first real call (13 Dec), kept as tests."""
import asyncio

from app import rules
from app.models import Call, Caption, Dose, HeardDose, HeardNote, Plan, PlanItem, SecondListen
from test_service import make_service

HER = ["Nahi, nahi. Kaunsi dawai leni hai mere ko?", "Haan, thoda gale mein dard hai.",
       "Haan, thoda bahut dard karta rehta hai, par main shaam ko walk ke liye jaati hoon."]
MIXED = ("Nahi, nahi. Kaunsi dawai leni hai mere ko? Yeh abhi wali goli nahi lag rahi. "
         "Ise abhi alag rakhiye aur Rohan se pooch lijiye.")


def test_quote_with_the_helpers_words_is_not_hers():
    assert not rules.said_by_her(MIXED, HER)
    assert rules.said_by_her("Nahi nahi, kaunsi dawai leni hai", HER)
    assert rules.said_by_her("भूल गई, नहीं ली", ["भूल गई, नहीं ली।"])
    assert not rules.said_by_her("haan le li", [])


def test_sore_throat_and_knee_are_different_news():
    throat = ("Has a slight sore throat, did gargles and feels okay now.", "thoda gale mein dard hai")
    knee = ("Her knee keeps aching a little.", "thoda bahut dard karta rehta hai")
    assert not rules.same_news(*throat, *knee)
    assert rules.same_news(*throat, "She has a sore throat but did gargles.", "")
    assert rules.same_news("Knee continues to ache a little.", "घुटना थोड़ा बहुत दर्द करता रहता है।",
                           "Mummyji has some persistent knee pain.", "Ghutna thoda bahut dard karta rehta hai.")


def finished(second, live_notes=()):
    async def go():
        svc, brain = make_service()
        brain.second = second
        svc._save_call(Call(id="c1", slot="08:00", started_at=svc.iso(), state="live",
                            doses=[Dose(item_id="t", name="Telma 40", time="08:00", live="unsure", quote=MIXED)],
                            captions=[Caption(id=f"a{n}", who="amma", text=t, at=svc.iso()) for n, t in enumerate(HER)]))
        for note in live_notes:
            svc.add_note("c1", *note)
        call = await svc.finish_call("c1", b"x")
        return call, [n for n in svc._notes() if n.call_id == "c1"]
    return asyncio.run(go())


def test_child_sees_only_her_words_as_the_quote():
    call, _ = finished(SecondListen(doses=[HeardDose(item_id="t", status="unsure", quote="Kaunsi dawai leni hai")]))
    assert call.doses[0].quote == "Kaunsi dawai leni hai"
    call, _ = finished(SecondListen())
    assert call.doses[0].quote == ""


def test_second_health_note_is_kept_and_repeat_is_not():
    live = [("health", "Has a slight sore throat.", "thoda gale mein dard hai", False)]
    _, notes = finished(SecondListen(notes=[
        HeardNote(kind="health", text="She has a sore throat.", quote="gale mein dard hai"),
        HeardNote(kind="health", text="Her knee keeps aching a little.", quote="thoda bahut dard karta rehta hai")]), live)
    assert sorted(n.text for n in notes) == ["Has a slight sore throat.", "Her knee keeps aching a little."]


def test_private_note_does_not_leak_through_different_wording():
    live = [("health", "Dizzy this morning.", "", True)]
    _, notes = finished(SecondListen(notes=[HeardNote(kind="health", text="Her head was spinning.", quote="")]), live)
    assert all(n.private for n in notes)


def test_same_news_under_another_heading_is_saved_once():
    live = [("feeling", "Mummyji's knee pain is better today; she applied oil and went for a walk to the temple.", "", False)]
    _, notes = finished(SecondListen(notes=[HeardNote(
        kind="health", text="Her knee pain felt better today after applying oil, and she walked to the temple.")]), live)
    assert len(notes) == 1


def test_request_replaces_the_same_thing_saved_as_a_plan():
    live = [("plan", "Mummyji asked about the TV recharge status.", "", False)]
    _, notes = finished(SecondListen(notes=[HeardNote(
        kind="request", text="Asked if Rohan has done the TV recharge status check.")]), live)
    assert [n.kind for n in notes] == ["request"]


NEWS = PlanItem(id="n", kind="topic", name="News", note="Tell her: Rohan is coming home on the 24th")


def test_topics_take_turns_and_news_always_goes_in():
    svc, _ = make_service()
    plan = Plan(items=[NEWS, PlanItem(id="k", kind="topic", name="Knee"), PlanItem(id="s", kind="topic", name="Sleep"),
                       PlanItem(id="l", kind="meal", name="Lunch")])
    first = {i.id for i in svc._talk_about(plan)}
    svc._save_call(Call(id="x", slot="08:00", started_at=svc.iso(), state="done"))
    second = {i.id for i in svc._talk_about(plan)}
    assert first == {"n", "l", "k"} and second == {"n", "l", "s"}


def test_news_is_told_once_but_not_lost_when_the_call_drops():
    svc, _ = make_service()
    plan = svc._plan()
    plan.items.append(NEWS)
    svc.store.put("plan", "plan", plan)
    call = Call(id="x", slot="08:00", started_at=svc.iso(), state="done",
                captions=[Caption(id="h1", who="helper", text="Namaste", at=svc.iso())])
    svc._save_call(call)
    svc._drop_shared_news("x")
    assert any(i.id == "n" for i in svc._plan().items)
    call.captions = [Caption(id=f"h{n}", who="helper", text="x", at=svc.iso()) for n in range(3)]
    svc._save_call(call)
    svc._drop_shared_news("x")
    assert not any(i.id == "n" for i in svc._plan().items)
