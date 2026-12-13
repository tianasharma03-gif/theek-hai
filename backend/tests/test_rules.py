import pytest
from app import rules
from app.models import Note, Plan, PlanItem, StripRead

T = PlanItem(id="t", kind="medicine", name="Telma", strength="40", time="08:00")
M = PlanItem(id="m", kind="medicine", name="Metformin", strength="500", time="20:00")
PLAN = Plan(items=[T, M])


@pytest.mark.parametrize("live,second,want", [
    ("taken", "taken", "taken"), ("taken", "unsure", "unsure"), ("taken", None, "unsure"),
    ("unsure", "taken", "unsure"), ("taken", "missed", "unsure"), ("missed", "unsure", "missed"),
    ("missed", "later", "missed"), ("later", None, "later"), ("later", "unsure", "later"),
    (None, None, "unsure"), ("unsure", "unsure", "unsure"),
])
def test_dose_status(live, second, want):
    assert rules.dose_status(live, second) == want


def strip(brand="Telma", strength="40", suffix="", readable=True):
    return StripRead(readable=readable, brand=brand, strength=strength, suffix=suffix)


def test_strip_matches_due_medicine():
    out = rules.compare_strip(strip(), strip(brand=" telma ", strength="40 mg"), [T], PLAN)
    assert out.result == "matches" and out.item_id == "t"
    assert out.say == "Haan, yeh aapki abhi wali goli se milti hai."


def test_strip_different_strength_or_not_due():
    assert rules.compare_strip(strip(strength="80"), strip(strength="80"), [T], PLAN).result == "different"
    out = rules.compare_strip(strip("Metformin", "500"), strip("Metformin", "500"), [T], PLAN)
    assert out.result == "different" and "Rohan se pooch lijiye" in out.say


def test_strip_suffix_matters():
    assert rules.compare_strip(strip(suffix="H"), strip(suffix="H"), [T], PLAN).result == "different"


def test_strip_readers_disagree_or_unreadable():
    assert rules.compare_strip(strip(), strip(strength="80"), [T], PLAN).result == "not_sure"
    assert rules.compare_strip(strip(), strip(readable=False), [T], PLAN).result == "not_sure"
    assert rules.compare_strip(strip(strength=""), strip(strength=""), [T], PLAN).result == "not_sure"
    assert rules.compare_strip(strip(brand=""), strip(brand=""), [T], PLAN).result == "not_sure"


def test_strip_plan_lacks_strength():
    due = PlanItem(id="x", kind="medicine", name="Telma", time="08:00")
    out = rules.compare_strip(strip(), strip(), [due], Plan(items=[due]), child_name="Priya")
    assert out.result == "not_sure" and "Priya se pooch lijiye" in out.say


@pytest.mark.parametrize("text", [
    "main gir gayi", "wo gir gaya tha", "seene mein dard hai", "saans nahi aa rahi", "behosh ho gayi",
    "गिर गई", "सीने में दर्द", "I fell down in the bathroom", "chest pain", "I can't breathe",
    "she fainted", "face is drooping",
])
def test_urgent_caught(text):
    assert rules.urgent_phrase(text)


@pytest.mark.parametrize("text", ["agar", "garam chai", "girl", "tabiyat theek hai", "Le lungi", "fall asleep"])
def test_urgent_not_fired(text):
    assert rules.urgent_phrase(text) is None


def test_missing_questions():
    assert len(rules.missing_questions(Plan())) == 1
    assert len(rules.missing_questions(Plan(items=[PlanItem(kind="meal", name="Lunch")]))) == 1
    plan = Plan(items=[PlanItem(kind="medicine", name="Telma", strength="40"),
                       PlanItem(kind="medicine", name="Pan", time="08:00"),
                       PlanItem(kind="medicine", name="Ecosprin")])
    assert len(rules.missing_questions(plan)) == 3
    assert rules.missing_questions(PLAN) == []


def note(kind, day, nid=None, private=False):
    return Note(id=nid or f"{kind}{day}", kind=kind, text="x", private=private, at=f"2026-12-{day:02d}T09:00:00+05:30")


def test_note_levels():
    assert rules.note_level(note("urgent", 10), []) == "urgent"
    assert rules.note_level(note("low_medicine", 10), []) == "watch"
    assert rules.note_level(note("happy", 10), []) == "info"
    assert rules.note_level(note("health", 10), []) == "info"
    assert rules.note_level(note("health", 10), [note("health", 6)]) == "watch"
    assert rules.note_level(note("health", 10), [note("health", 1)]) == "info"
    assert rules.note_level(note("food", 10), [note("food", 9), note("food", 7)]) == "watch"
    assert rules.note_level(note("food", 10), [note("food", 9), note("food", 5)]) == "info"
    assert rules.note_level(note("sleep", 10), [note("sleep", 10, "other"), note("sleep", 9)]) == "info"


def test_visible_and_due():
    assert rules.visible_to_child(note("happy", 1))
    assert not rules.visible_to_child(note("feeling", 1, private=True))
    assert rules.visible_to_child(note("urgent", 1, private=True))
    assert rules.visible_to_child(note("low_medicine", 1, private=True))
    assert rules.due_items(PLAN, "08:00") == [T]
    assert rules.due_items(PLAN, "09:00") == []
