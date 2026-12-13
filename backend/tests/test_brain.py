import asyncio

from app import brain, config
from app.brain import LISTEN_PROMPT, RehearsalBrain
from app.config import NOT_CONNECTED, Settings
from app.models import PlanItem


def test_second_listener_prompt_has_examples():
    for phrase in ("le lungi", "kha lungi", "abhi leti hoon", "le li", "kha li", "haan le liya", "nahi li", "bhool gayi"):
        assert phrase in LISTEN_PROMPT
    assert "never taken" in LISTEN_PROMPT


def test_readiness_rehearsal():
    assert Settings(voice_mode="rehearsal").readiness() == (True, "")


def test_readiness_live_not_connected(monkeypatch):
    config._ready_cache.clear()
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    assert Settings(voice_mode="live", project="").readiness() == (False, NOT_CONNECTED)


def test_readiness_live_adc_missing_then_cached(monkeypatch):
    import google.auth

    config._ready_cache.clear()
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    def boom(*a, **k):
        raise google.auth.exceptions.DefaultCredentialsError("none")

    monkeypatch.setattr(google.auth, "default", boom)
    assert Settings(voice_mode="live", project="p").readiness() == (False, NOT_CONNECTED)
    monkeypatch.setattr(google.auth, "default", lambda *a, **k: (object(), "p"))
    assert Settings(voice_mode="live", project="p").readiness() == (True, "")
    monkeypatch.setattr(google.auth, "default", boom)
    assert Settings(voice_mode="live", project="p").readiness() == (True, "")   # cached
    config._ready_cache.clear()


def test_readiness_api_key(monkeypatch):
    config._ready_cache.clear()
    monkeypatch.setenv("GOOGLE_API_KEY", "secret-key-value")
    ok, msg = Settings(voice_mode="live").readiness()
    assert ok and "secret-key-value" not in msg
    config._ready_cache.clear()


def test_rehearsal_draft_plan_parse():
    plan = asyncio.run(RehearsalBrain().draft_plan(
        "Amma takes Telma 40 at 8 am and Glycomet 500 at 9 pm. Lunch by 1:30. Ask about her knee.", None))
    meds = {i.name: i for i in plan.items if i.kind == "medicine"}
    assert meds["Telma"].strength == "40" and meds["Telma"].time == "08:00"
    assert meds["Glycomet"].strength == "500" and meds["Glycomet"].time == "21:00"
    assert [i for i in plan.items if i.kind == "meal"][0].time == "13:30"
    assert "knee" in [i for i in plan.items if i.kind == "topic"][0].note
    assert all(i.id for i in plan.items)


def test_rehearsal_draft_suffix_purpose_and_keeps_ids():
    b = RehearsalBrain()
    p1 = asyncio.run(b.draft_plan("Telma 40 H at 8 am", None))
    assert (p1.items[0].name, p1.items[0].strength, p1.items[0].suffix) == ("Telma", "40", "H")
    p2 = asyncio.run(b.draft_plan("BP tablet at 8", p1))
    bp = [i for i in p2.items if i.name == "BP tablet"][0]
    assert bp.purpose == "BP" and bp.strength == "" and bp.time == "08:00"
    assert p2.items[0].id == p1.items[0].id


def test_rehearsal_listen_again_says_taken():
    items = [PlanItem(id="a", kind="medicine", name="Telma", strength="40", time="08:00")]
    r = asyncio.run(RehearsalBrain().listen_again(b"", items))
    assert r.doses[0].item_id == "a" and r.doses[0].status == "taken"


def test_real_brain_config_offline():
    cfg = brain.Brain(Settings(voice_mode="live", project="p"))._config("sys", brain.Plan)
    assert cfg.temperature is None
    assert cfg.thinking_config.thinking_level.name == "LOW"
