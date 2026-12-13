"""Google is sometimes slow: retry once on busy errors, never on real refusals."""
import asyncio
from types import SimpleNamespace as NS

import pytest

from app.brain import Brain, BrainError
from app.config import Settings


class Busy(Exception):
    def __init__(self, code):
        super().__init__(str(code))
        self.code = code


def brain_with(*results):
    seen, queue = [], list(results)

    async def generate_content(**kw):
        seen.append(kw)
        r = queue.pop(0)
        if isinstance(r, Exception):
            raise r
        return NS(text=r, parsed=None)

    b = Brain(Settings())
    b._client = NS(aio=NS(models=NS(generate_content=generate_content)))
    return b, seen


def test_retries_once_when_google_is_slow():
    b, seen = brain_with(Busy(504), "Yes, I took it.")
    assert asyncio.run(b.to_english("Haan, le li")) == "Yes, I took it."
    assert len(seen) == 2


def test_gives_up_after_second_slow_answer():
    b, seen = brain_with(Busy(504), Busy(503))
    with pytest.raises(BrainError):
        asyncio.run(b.to_english("Haan"))
    assert len(seen) == 2


def test_does_not_retry_a_refusal():
    b, seen = brain_with(Busy(403))
    with pytest.raises(BrainError):
        asyncio.run(b.to_english("Haan"))
    assert len(seen) == 1


def test_captions_use_the_fast_model():
    b, seen = brain_with("ok")
    asyncio.run(b.to_english("Haan"))
    assert seen[0]["model"] == "gemini-3.5-flash-lite"
    assert seen[0]["config"].thinking_config is None


def test_slow_strong_model_falls_back_to_the_fast_one():
    b, seen = brain_with(Busy(504), "x")
    with pytest.raises(BrainError):                     # the fake reply is not a SecondListen
        asyncio.run(b.listen_again(b"w", []))
    assert [k["model"] for k in seen] == ["gemini-4-hydrogen", "gemini-3.5-flash-lite"]
