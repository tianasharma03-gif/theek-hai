"""Scripted call: Hinglish captions on a timer, no audio, no AI. Uses the same hooks as the live call."""
from __future__ import annotations

import asyncio
from typing import AsyncIterator

from .config import Settings
from .models import Call
from .voice_types import CallContext, CallHooks, CallOutput

GAP = 1.5
STRIP_WAIT = 8.0


async def run_rehearsal_call(
    call: Call,
    context: CallContext,
    audio_in: AsyncIterator[bytes],
    out: CallOutput,
    hooks: CallHooks,
    settings: Settings | None = None,
    *,
    delay: float = GAP,
) -> None:
    parent, child = context.family.parent_name, context.family.child_name
    ended = asyncio.Event()

    async def drain() -> None:
        async for _ in audio_in:
            pass
        ended.set()

    drain_task = asyncio.create_task(drain())
    seq = 0
    waiting_strip = False

    async def check_strip() -> None:
        nonlocal seq, waiting_strip
        outcome = hooks.next_strip_outcome()
        if outcome is not None:
            waiting_strip = False
            seq += 1
            await hooks.caption(f"r{seq}", "helper", outcome.say, True)

    async def nap(seconds: float) -> bool:
        """Wait, watching for a strip result. True when the call has ended."""
        loop = asyncio.get_running_loop()
        end = loop.time() + seconds
        while True:
            if ended.is_set():
                return True
            await check_strip()
            left = end - loop.time()
            if left <= 0:
                return False
            try:
                await asyncio.wait_for(ended.wait(), timeout=min(0.2, left))
            except asyncio.TimeoutError:
                pass

    async def say(who: str, text: str) -> bool:
        nonlocal seq
        if await nap(delay):
            return True
        seq += 1
        await hooks.caption(f"r{seq}", who, text, True)
        return False

    meds = ", ".join(i.name for i in context.due) or "dawai"
    try:
        if await say("helper", f"Namaste {parent}ji. Main aapki AI helper hoon, {child} ne mujhe set kiya hai."):
            return
        if await say("helper", f"{meds} ka time ho gaya. Kya aapne le li?"):
            return
        if await say("amma", "Haan beta, le li."):
            return
        for item in context.due:
            await hooks.record_live_dose(item.id, "taken", "Haan beta, le li")
        if await say("helper", f"Bahut accha. Aaj tabiyat kaisi hai, {parent}ji?"):
            return
        if await say("amma", "Thoda chakkar aa raha hai."):
            return
        await hooks.add_note("health", "Felt a little dizzy this morning", "thoda chakkar aa raha hai", False)
        if await say("helper", "Aap aaram se baithiye. Yeh doctor ya " + child + " se poochna better rahega."):
            return
        if await say("amma", "Ek aur baat, TV ka subscription khatam ho gaya hai."):
            return
        await hooks.add_note("request", "Her TV subscription needs a recharge", "TV ka subscription khatam ho gaya hai", False)
        if await say("helper", "Theek hai, main " + child + " ko bata dungi."):
            return
        if await say("amma", "Yeh doosri goli kaunsi hai, mujhe samajh nahi aa raha."):
            return
        await hooks.show_strip()
        waiting_strip = True
        if await say("helper", "Neeche bade button ko dabaiye aur strip dikhaiye."):
            return
        waited = 0.0
        while waiting_strip and waited < min(STRIP_WAIT, delay * 5):
            if await nap(0.2):
                return
            waited += 0.2
        if await say("helper", f"Main {child} ko batane wali hoon ki goli le li, thoda chakkar aaya, aur TV ka recharge chahiye. Theek hai?"):
            return
        if await say("amma", "Haan, theek hai."):
            return
        await say("helper", f"Dhanyavaad {parent}ji. Apna khayal rakhiye. Namaste.")
    finally:
        drain_task.cancel()
        try:
            await drain_task
        except BaseException:
            pass
