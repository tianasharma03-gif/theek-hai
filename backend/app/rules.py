"""Pure decision rules. No I/O. Gemini proposes, these functions decide."""
from __future__ import annotations
import re
from datetime import datetime, timedelta
from .models import DoseStatus, Heard, Note, Plan, PlanItem, StripOutcome, StripRead


def dose_status(live: Heard | None, second: Heard | None) -> DoseStatus:
    if live == "taken" and second == "taken":
        return "taken"
    if "taken" in (live, second):
        return "unsure"
    if "missed" in (live, second):
        return "missed"
    if "later" in (live, second):
        return "later"
    return "unsure"


# ---- news from the child ----

TELL_HER = "Tell her:"


def is_news(item) -> bool:
    """Something the child wants shared with her, not asked."""
    return item.kind == "topic" and item.note.startswith(TELL_HER)


# ---- her own words ----

_FILLER = {"a", "an", "the", "and", "is", "has", "had", "her", "she", "to", "for", "of", "in", "on", "it", "that", "with",
           "some", "said", "says", "was", "but", "now", "very", "feels", "felt", "feeling", "rohan", "mummy", "mummyji",
           "mentioned", "slight", "little", "bit", "still", "keeps", "continues", "persistent", "pain", "painful", "ache",
           "aches", "aching", "hurts", "hurting"}


def _words(text: str) -> set[str]:
    # split on spaces, not \w: Hindi vowel signs are not word characters in Python
    return {w for w in (p.strip(".,?!\"'।()-…:;").lower() for p in (text or "").split()) if w}


def said_by_her(quote: str, her_lines: list[str]) -> bool:
    """True when most of the quote's words are in what she said. A model can mix in its own words."""
    q = _words(quote)
    return bool(q) and len(q & _words(" ".join(her_lines))) / len(q) >= 0.6


def same_news(text_a: str, quote_a: str, text_b: str, quote_b: str) -> bool:
    """Two notes of one kind are the same news when their quotes or their main English words overlap."""
    def overlap(a: set[str], b: set[str]) -> float:
        return len(a & b) / min(len(a), len(b)) if a and b else 0.0

    return (overlap(_words(quote_a), _words(quote_b)) >= 0.8
            or overlap(_words(text_a) - _FILLER, _words(text_b) - _FILLER) >= 0.5)


def same_news_any_kind(text_a: str, text_b: str) -> bool:
    """Stricter check for notes of different kinds: at least three main words in common."""
    a, b = _words(text_a) - _FILLER, _words(text_b) - _FILLER
    return len(a & b) >= 3 and len(a & b) / min(len(a), len(b)) >= 0.5


# ---- strip comparison ----

def _brand(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def _strength(s: str) -> str:
    m = re.search(r"\d+(?:\.\d+)?", s or "")
    return m.group(0) if m else ""


def _suffix(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def _full_name(item: PlanItem) -> str:
    return " ".join(p for p in (item.name, item.strength, item.suffix) if p)


def compare_strip(a: StripRead, b: StripRead, due: list[PlanItem], plan: Plan,
                  child_name: str = "Rohan") -> StripOutcome:
    ask = f"{child_name} se pooch lijiye."
    not_sure = StripOutcome(
        result="not_sure", say=f"Mujhe theek se nahi dikh raha. {ask}",
        english="I could not read the strip clearly. Please ask her child.")

    if not (a.readable and b.readable):
        return not_sure
    key_a = (_brand(a.brand), _strength(a.strength), _suffix(a.suffix))
    key_b = (_brand(b.brand), _strength(b.strength), _suffix(b.suffix))
    if key_a != key_b or not key_a[0] or not key_a[1]:
        return not_sure

    medicines = [i for i in plan.items if i.kind == "medicine"] + [i for i in due if i.kind == "medicine"]
    for item in due:
        if item.kind == "medicine" and (_brand(item.name), _strength(item.strength), _suffix(item.suffix)) == key_a:
            return StripOutcome(
                result="matches", item_id=item.id or None,
                say="Haan, yeh aapki abhi wali goli se milti hai.",
                english=f"The strip matches {_full_name(item)}, which is due now.")
    if any(_brand(i.name) == key_a[0] and not _strength(i.strength) for i in medicines):
        return not_sure
    return StripOutcome(
        result="different",
        say=f"Yeh abhi wali goli nahi lag rahi. Ise abhi alag rakhiye aur {ask}",
        english=f"The strip reads {' '.join(p for p in (a.brand, a.strength, a.suffix) if p)}. That is not the medicine due now.")


# ---- urgent words ----

_URGENT = re.compile("|".join([
    # English
    r"\b(?:fell down|fell over|i fell|have fallen|has fallen|had a fall|took a fall)\b",
    r"\bchest (?:pain|hurts)\b", r"\bpain in (?:my |her )?chest\b",
    r"\b(?:can ?not|can't|cant|unable to) breathe\b",
    r"\b(?:short of breath|trouble breathing|difficulty breathing|hard to breathe)\b",
    r"\b(?:fainted|fainting|passed out|blacked out)\b",
    r"\bstroke\b", r"\bface (?:is )?drooping\b", r"\bslurred\b",
    # Roman Hindi
    # "goli gir gayi" means the tablet fell, not her
    r"(?<!goli )(?<!dawai )(?<!dawa )(?<!tablet )(?<!phone )(?<!chashma )\bgir\s+(?:gayi|gaya|gai|gaye|gayee|padi|pada)\b",
    r"\b(?:seene|chhati|chati)\s+(?:mein|me|main)\s+(?:\w+\s+){0,3}dard\b",
    r"\bs[a]+ns\s+nahi(?:n)?\s+a\w*",
    r"\bs[a]+ns\s+(?:lene\s+)?(?:mein|me)\s+(?:takleef|dikkat)\b",
    r"\bbehosh\b", r"\blakwa\b|\blaqwa\b",
    # Devanagari (no \b: vowel signs break word boundaries)
    r"(?<!गोली )(?<!दवाई )(?<!दवा )(?<!टैबलेट )(?<!फोन )(?<!फ़ोन )(?<!चश्मा )गिर (?:गई|गयी|गया|पड़ी|पड़ा)",
    r"(?:सीने|छाती) में (?:\S+ ){0,3}दर्द", "सांस नहीं", "साँस नहीं",
    r"(?:सांस|साँस) (?:लेने )?में (?:\S+ )?(?:तकलीफ|तकलीफ़|दिक्कत)", "बेहोश", "लकवा",
    # Bengali
    "পড়ে গেছি", "পড়ে গিয়েছি", "পড়ে গেলাম", r"বুকে (?:\S+ ){0,2}(?:ব্যথা|ব্যাথা)",
    r"(?:শ্বাস|নিশ্বাস|নিঃশ্বাস) নিতে", "অজ্ঞান",
]), re.IGNORECASE)


_KEEP_PRIVATE = re.compile(
    r"\bmat\s+bata\w*|\bna\s+batana\b|\bdon'?t tell\b|मत बता|ना बताना|न बताना|বলো না|বলবে না", re.IGNORECASE)


def asks_privacy(text: str) -> bool:
    """She asked for something not to be shared. Code checks this as well as the models."""
    return bool(_KEEP_PRIVATE.search(text or ""))


def urgent_phrase(text: str) -> str | None:
    m = _URGENT.search(text or "")
    return m.group(0) if m else None


# ---- plan questions ----

def missing_questions(plan: Plan) -> list[str]:
    meds = [i for i in plan.items if i.kind == "medicine"]
    if not meds:
        return ["Which medicine should I ask Mummy about, and at what time?"]
    out = []
    for m in meds:
        no_time, no_strength = not m.time, not _strength(m.strength)
        if no_time and no_strength:
            out.append(f"What time and what strength is {m.name}? It is the number printed on the strip.")
        elif no_time:
            out.append(f"What time should Mummy take {m.name}?")
        elif no_strength:
            out.append(f"What is the strength of {m.name}? It is the number printed on the strip.")
    return out


# ---- notes ----

def _when(note: Note) -> datetime:
    return datetime.fromisoformat(note.at)


def note_level(note: Note, history: list[Note]) -> str:
    if note.kind == "urgent":
        return "urgent"
    others = [h for h in history if h.id != note.id and h.kind == note.kind]
    when = _when(note)
    if note.kind == "health":
        if any(abs(when - _when(h)) <= timedelta(days=7) for h in others):
            return "watch"
    elif note.kind in ("food", "sleep"):
        days = {_when(h).date() for h in others if 0 <= (when.date() - _when(h).date()).days <= 4}
        days.add(when.date())
        if len(days) >= 3:
            return "watch"
    elif note.kind == "low_medicine":
        return "watch"
    return "info"


def visible_to_child(note: Note) -> bool:
    return (not note.private) or note.kind in ("urgent", "low_medicine")


def due_items(plan: Plan, slot: str) -> list[PlanItem]:
    return [i for i in plan.items if i.kind == "medicine" and i.time == slot]
