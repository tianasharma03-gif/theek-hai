"""Run clips through a live Theek Hai server, one real call at a time.

WARNING: every clip is a real call. In live mode each call uses the Gemini voice
model and costs money. The run also RESETS the server to the "week" sample data,
which deletes the local demo data (calls, notes, chat, plan).
"""
from __future__ import annotations
import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import httpx
import numpy as np
from websockets.asyncio.client import connect

from tb_common import (CLIPS, CONDITIONS, RESULTS, SR, ffmpeg_to_pcm, load_sentences,
                       read_wav_pcm16, speaker_type, split_clip_name)

CHUNK_S = 0.1
CHUNK_BYTES = int(SR * CHUNK_S) * 2
OVERHEAD_S = 45  # rough: greeting + reply + second listener per call
MAX_CONSECUTIVE_ERRORS = 5


@dataclass
class Cfg:
    quiet_s: float = 1.2        # "no audio for" this long means the helper finished a turn
    pace: float = 1.0           # 1.0 = real time; tests use 0
    greeting_timeout: float = 30.0
    reply_timeout: float = 20.0
    done_timeout: float = 90.0


def check_state(state: dict) -> str | None:
    """Plain refusal message, or None when it is fine to run."""
    if state.get("mode") == "rehearsal":
        return ("The server is in rehearsal mode (scripted, not AI). Results would say nothing "
                "about Gemini. Start it in live mode and try again.")
    if not state.get("ready", False):
        return ("The server is not ready for live calls: " + (state.get("ready_message") or "no reason given")
                + ". Fix that and try again.")
    return None


def find_clips(clips_dir: Path, conditions, speakers, sentence_ids, known_ids) -> list[dict]:
    out = []
    for cond in conditions:
        for f in sorted((clips_dir / cond).glob("*.wav")):
            speaker, sid = split_clip_name(f)
            if sid not in known_ids:
                continue
            if speakers and speaker not in speakers:
                continue
            if sentence_ids and sid not in sentence_ids:
                continue
            out.append({"path": f, "condition": cond, "speaker": speaker, "sentence_id": sid})
    return out


def speech_end_seconds(path: Path, clips_dir: Path) -> float:
    """End of speech, judged from the clean clip when we have it (noise hides the real end)."""
    clean = clips_dir / "clean" / path.name
    x = ffmpeg_to_pcm(clean if clean.exists() else path)
    n = len(x) // int(SR * CHUNK_S)
    if n == 0:
        return len(x) / SR
    frames = x[: n * int(SR * CHUNK_S)].reshape(n, -1)
    level = np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1))
    active = np.nonzero(level > 0.1 * level.max())[0]
    return float((active[-1] + 1) * CHUNK_S) if len(active) else len(x) / SR


class Listener:
    def __init__(self):
        self.audio_times: list[float] = []
        self.urgent = False
        self.error: str | None = None
        self.ended = False

    async def run(self, ws):
        try:
            async for m in ws:
                now = time.monotonic()
                if isinstance(m, (bytes, bytearray)):
                    self.audio_times.append(now)
                else:
                    try:
                        d = json.loads(m)
                    except ValueError:
                        continue
                    t = d.get("type")
                    if t == "urgent":
                        self.urgent = True
                    elif t == "error":
                        self.error = "server error message"
                    elif t == "ended":
                        self.ended = True
        except Exception:
            self.ended = True

    def last_audio(self):
        return self.audio_times[-1] if self.audio_times else None


async def run_one(http: httpx.AsyncClient, ws_base: str, clip: dict, clips_dir: Path, cfg: Cfg) -> dict:
    row = {"reply_delay_s": None, "live": None, "second": None, "final": None, "urgent_raised": False}
    r = await http.post("/api/demo/call", json={})
    if r.status_code != 200:
        raise RuntimeError(f"could not start call (HTTP {r.status_code})")
    call_id = r.json()["id"]
    pcm = read_wav_pcm16(clip["path"])
    speech_end = speech_end_seconds(clip["path"], clips_dir)
    lis = Listener()
    async with connect(f"{ws_base}/ws/call/{call_id}", max_size=None) as ws:
        task = asyncio.create_task(lis.run(ws))
        try:
            # 1. wait for the helper's first turn to finish
            t_wait = time.monotonic()
            while not lis.audio_times:
                if time.monotonic() - t_wait > cfg.greeting_timeout or lis.ended:
                    raise RuntimeError("the helper never spoke first")
                await asyncio.sleep(0.05)
            while time.monotonic() - lis.last_audio() < cfg.quiet_s:
                await asyncio.sleep(0.05)
            # 2. stream the clip in real time, then silence
            t0 = time.monotonic()
            n_chunks = (len(pcm) + CHUNK_BYTES - 1) // CHUNK_BYTES
            for i in range(n_chunks):
                if cfg.pace:
                    await asyncio.sleep(max(0.0, t0 + i * CHUNK_S * cfg.pace - time.monotonic()))
                chunk = pcm[i * CHUNK_BYTES:(i + 1) * CHUNK_BYTES].ljust(CHUNK_BYTES, b"\0")
                await ws.send(chunk)
            silence = b"\0" * CHUNK_BYTES
            t_silence = time.monotonic()
            reply_start = None
            while True:
                now = time.monotonic()
                after = [t for t in lis.audio_times if t >= t0]
                if after and reply_start is None:
                    reply_start = after[0]
                if reply_start is not None and now - lis.last_audio() >= cfg.quiet_s:
                    break
                if now - t_silence > cfg.reply_timeout or lis.ended:
                    break
                await ws.send(silence)
                await asyncio.sleep(CHUNK_S * cfg.pace)
            if reply_start is not None:
                row["reply_delay_s"] = round(reply_start - (t0 + speech_end * cfg.pace), 3)
            else:
                row["no_reply"] = True
            await ws.send(json.dumps({"type": "end"}))
            # 3. wait for the call to finish
            t_done = time.monotonic()
            call = None
            while time.monotonic() - t_done < cfg.done_timeout:
                st = (await http.get("/api/state")).json()
                call = next((c for c in st["calls"] if c["id"] == call_id), None)
                if call and call["state"] == "done":
                    break
                await asyncio.sleep(0.5 if cfg.pace else 0.05)
            else:
                raise RuntimeError("the call did not reach 'done' in time")
            dose = call["doses"][0] if call["doses"] else None
            if dose is None:
                raise RuntimeError("the call has no doses")
            row.update(live=dose.get("live"), second=dose.get("second"), final=dose.get("status"))
            note_urgent = any(n.get("call_id") == call_id and n.get("level") == "urgent" for n in st["notes"])
            row["urgent_raised"] = bool(lis.urgent or note_urgent)
            if lis.error:
                row["server_error"] = lis.error
        finally:
            task.cancel()
    return row


def done_keys(path: Path) -> set:
    keys = set()
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                d = json.loads(line)
                if not d.get("error"):
                    keys.add((d["condition"], d["speaker"], d["sentence_id"]))
    return keys


def noise_source_text(clips_dir: Path) -> str:
    p = clips_dir / "noise_source.json"
    return json.loads(p.read_text()).get("noise_source", "unknown") if p.exists() else "unknown"


async def amain(args, http: httpx.AsyncClient, ws_base: str, cfg: Cfg) -> int:
    try:
        state = (await http.get("/api/state")).json()
    except Exception as e:
        print(f"Cannot reach the server at {args.server}: {type(e).__name__}. Is it running?")
        return 2
    refusal = check_state(state)
    if refusal:
        print("Refusing to run. " + refusal)
        return 2
    sentences = {s["id"]: s for s in load_sentences(args.sentences_file)}
    conditions = args.conditions.split(",") if args.conditions else CONDITIONS
    bad = [c for c in conditions if c not in CONDITIONS]
    if bad:
        print(f"Unknown conditions: {bad}. Use any of {CONDITIONS}.")
        return 2
    clips = find_clips(args.clips, conditions,
                       args.speakers.split(",") if args.speakers else None,
                       args.sentences.split(",") if args.sentences else None, set(sentences))
    rdir = args.results or RESULTS
    rdir.mkdir(parents=True, exist_ok=True)
    if args.resume:
        if args.run:
            out = rdir / f"{args.run}.jsonl"
        else:
            existing = sorted(rdir.glob("*.jsonl"))
            if not existing:
                print("Nothing to resume: no results file yet.")
                return 2
            out = existing[-1]
        skip = done_keys(out)
        clips = [c for c in clips if (c["condition"], c["speaker"], c["sentence_id"]) not in skip]
    else:
        out = rdir / f"{args.run or 'run-' + datetime.now().strftime('%Y%m%d-%H%M%S')}.jsonl"
    if args.limit:
        clips = clips[: args.limit]
    if not clips:
        print("No clips to run. Make them with placeholder_voices.py and make_noise.py, or check your filters.")
        return 1
    total_s = sum(len(read_wav_pcm16(c["path"])) / 2 / SR + OVERHEAD_S for c in clips)
    print(f"{len(clips)} calls, about {total_s / 60:.0f} minutes (rough). One at a time. Results: {out}")
    print("Each call is a real call and costs money.")
    if len(clips) > 20 and not args.yes:
        print(f"That is more than 20 calls. Add --yes to go ahead.")
        return 2
    print("This run RESETS the server to the 'week' sample data. That DELETES local demo data "
          "(calls, notes, chat, plan).")
    if not args.yes_reset:
        if sys.stdin.isatty():
            if input("Type yes to reset and continue: ").strip().lower() != "yes":
                print("Not confirmed. Nothing was changed.")
                return 2
        else:
            print("Add --yes-reset to confirm the reset. Nothing was changed.")
            return 2
    r = await http.post("/api/demo/reset", json={"seed": "week"})
    if r.status_code != 200:
        print(f"Reset failed (HTTP {r.status_code}). Stopping.")
        return 2
    src = noise_source_text(args.clips)
    errors = streak = 0
    for i, c in enumerate(clips, 1):
        row = {"run": out.stem, "ts": datetime.now().isoformat(timespec="seconds"),
               "condition": c["condition"], "speaker": c["speaker"],
               "speaker_type": speaker_type(c["speaker"]), "sentence_id": c["sentence_id"],
               "lang": args.lang, "expected": sentences[c["sentence_id"]]["expected"],
               "urgent_expected": bool(sentences[c["sentence_id"]]["urgent"]), "noise_source": src,
               "error": None}
        try:
            if i > 1:  # every call starts from the same history, so earlier clips can't sway later ones
                (await http.post("/api/demo/reset", json={"seed": "week"})).raise_for_status()
            row.update(await run_one(http, ws_base, c, args.clips, cfg))
            streak = 0
        except Exception as e:
            row["error"] = f"{type(e).__name__}: {e}"
            errors += 1
            streak += 1
        with out.open("a") as f:
            f.write(json.dumps(row) + "\n")
        print(f"[{i}/{len(clips)}] {c['condition']} {c['speaker']} {c['sentence_id']}: "
              f"{'ERROR ' + row['error'] if row['error'] else row['final']}")
        if streak >= MAX_CONSECUTIVE_ERRORS:
            print(f"Stopping early: {streak} errors in a row. {len(clips) - i} clips not run.")
            break
    print(f"Done. {errors} errors. Next: python testbench/score.py {out}")
    return 0 if errors == 0 else 1


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--clips", type=Path, default=CLIPS)
    ap.add_argument("--results", type=Path, default=None)
    ap.add_argument("--sentences-file", type=Path, default=None, help="default testbench/sentences.json")
    ap.add_argument("--lang", default="hi")
    ap.add_argument("--conditions", help="comma list of: " + ",".join(CONDITIONS))
    ap.add_argument("--speakers", help="comma list of speaker names")
    ap.add_argument("--sentences", help="comma list of sentence ids, e.g. s01,s04")
    ap.add_argument("--limit", type=int, help="run at most this many calls")
    ap.add_argument("--run", help="name of the results file (without .jsonl)")
    ap.add_argument("--resume", action="store_true", help="skip clips already done without error")
    ap.add_argument("--yes", action="store_true", help="allow more than 20 calls")
    ap.add_argument("--yes-reset", action="store_true", help="confirm that the reset deletes local demo data")
    return ap


def main(argv=None, transport=None, ws_base=None, cfg: Cfg | None = None) -> int:
    args = build_parser().parse_args(argv)
    base = args.server.rstrip("/")
    wb = ws_base or base.replace("http://", "ws://").replace("https://", "wss://")

    async def go():
        async with httpx.AsyncClient(base_url=base, transport=transport, timeout=30) as http:
            return await amain(args, http, wb, cfg or Cfg())
    return asyncio.run(go())


if __name__ == "__main__":
    raise SystemExit(main())
