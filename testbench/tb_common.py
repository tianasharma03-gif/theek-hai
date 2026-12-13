"""Shared helpers for the noisy-line bench."""
from __future__ import annotations
import json
import subprocess
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
CLIPS = HERE / "clips"
RESULTS = HERE / "results"
NOISE_DIR = HERE / "noise"
SR = 16000
CONDITIONS = ["quiet", "phone", "phone_tv", "phone_loud"]
SPEAKER_SEP = "__"


def load_sentences(path: Path | None = None) -> list[dict]:
    path = path or HERE / "sentences.json"
    return json.loads(Path(path).read_text(encoding="utf-8"))["sentences"]


def speaker_type(speaker: str) -> str:
    """Computer voices are named synthetic-*; everything else is a person."""
    return "computer voice" if speaker.startswith("synthetic-") else "people"


def split_clip_name(path: Path) -> tuple[str, str]:
    stem = Path(path).stem
    speaker, _, sid = stem.partition(SPEAKER_SEP)
    return speaker, sid


def ffmpeg_to_pcm(path: Path, rate: int = SR) -> np.ndarray:
    """Any audio file -> float32 mono array in [-1, 1] at `rate`."""
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
        capture_output=True, check=True,
    ).stdout
    return np.frombuffer(out, dtype="<i2").astype(np.float32) / 32768.0


def write_wav(path: Path, x: np.ndarray, rate: int = SR) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(x, -1.0, 1.0) * 32767.0).round().astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def read_wav_pcm16(path: Path) -> bytes:
    """Raw PCM16 mono 16 kHz bytes of a wav made by this bench."""
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2
        return w.readframes(w.getnframes())
