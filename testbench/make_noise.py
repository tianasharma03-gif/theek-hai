"""Make 4 line conditions from clips/clean/*.wav. Deterministic.

quiet       16 kHz clean
phone       300-3400 Hz band-pass, 8 kHz G.711 mu-law round trip, back to 16 kHz
phone_tv    background at 10 dB SNR mixed in BEFORE the phone chain
phone_loud  background at 3 dB SNR before the phone chain, then 60-120 ms dropouts (~5% of time)
"""
from __future__ import annotations
import argparse
import json
import zlib
from pathlib import Path

import numpy as np

from tb_common import CLIPS, NOISE_DIR, SR, ffmpeg_to_pcm, write_wav

SEED = 20240611


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)) + 1e-20))


def pink_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    spec = rng.standard_normal(n // 2 + 1) + 1j * rng.standard_normal(n // 2 + 1)
    f = np.arange(len(spec), dtype=np.float64)
    f[0] = 1.0
    spec /= np.sqrt(f)
    spec[0] = 0
    x = np.fft.irfft(spec, n)
    return x / rms(x)


def babble_like(n: int, rng: np.random.Generator, voices: int = 6) -> np.ndarray:
    """Several 'talkers': pink noise shaped to the speech band, chopped at syllable rate."""
    out = np.zeros(n)
    t = np.arange(n) / SR
    for _ in range(voices):
        base = pink_noise(n, rng)
        spec = np.fft.rfft(base)
        freqs = np.fft.rfftfreq(n, 1 / SR)
        spec *= np.exp(-0.5 * ((freqs - rng.uniform(300, 1200)) / 900.0) ** 2)
        voice = np.fft.irfft(spec, n)
        rate = rng.uniform(2.5, 5.0)
        env = 0.5 + 0.5 * np.sin(2 * np.pi * rate * t + rng.uniform(0, 6.28) + 2 * np.sin(2 * np.pi * 0.3 * t))
        out += voice * env ** 2 * (rng.random() * 0.5 + 0.5)
    return out / rms(out)


def load_background_files() -> list[np.ndarray]:
    files = sorted(NOISE_DIR.glob("*.wav")) if NOISE_DIR.is_dir() else []
    return [ffmpeg_to_pcm(f) for f in files]


def noise_source() -> str:
    files = sorted(NOISE_DIR.glob("*.wav")) if NOISE_DIR.is_dir() else []
    if files:
        return "real recordings: " + ", ".join(f.name for f in files)
    return "generated pink and babble-like noise (fixed seed), not a real recording"


def background(n: int, key: str, files: list[np.ndarray]) -> np.ndarray:
    """Background of length n, chosen deterministically from the clip key."""
    rng = np.random.default_rng(SEED + zlib.crc32(key.encode()))
    if files:
        src = files[int(rng.integers(len(files)))]
        if len(src) < 2:
            raise ValueError("noise file too short")
        start = int(rng.integers(len(src)))
        idx = (start + np.arange(n)) % len(src)
        x = src[idx].astype(np.float64)
        return x / rms(x)
    x = 0.4 * pink_noise(n, rng) + 0.6 * babble_like(n, rng)
    return x / rms(x)


def mix_snr(speech: np.ndarray, noise: np.ndarray, snr_db: float) -> np.ndarray:
    """Scale noise so 10*log10(rms(speech)^2 / rms(noise)^2) == snr_db over the whole clip."""
    gain = rms(speech) / (rms(noise) * 10 ** (snr_db / 20))
    return speech + noise * gain


def bandpass(x: np.ndarray, lo: float = 300.0, hi: float = 3400.0) -> np.ndarray:
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    edge = 60.0
    mask = np.clip((f - (lo - edge)) / edge, 0, 1) * np.clip(((hi + edge) - f) / edge, 0, 1)
    return np.fft.irfft(spec * mask, len(x))


def mulaw_roundtrip(x: np.ndarray, mu: float = 255.0) -> np.ndarray:
    x = np.clip(x, -1, 1)
    y = np.sign(x) * np.log1p(mu * np.abs(x)) / np.log1p(mu)
    q = np.round((y + 1) / 2 * 255).clip(0, 255)  # 8-bit codes
    y = q / 255 * 2 - 1
    return np.sign(y) * ((1 + mu) ** np.abs(y) - 1) / mu


def phone(x: np.ndarray) -> np.ndarray:
    n = len(x)
    x = bandpass(x)
    x8 = x[::2]  # content is below 3.5 kHz so plain decimation is safe
    x8 = mulaw_roundtrip(x8)
    return np.fft.irfft(np.fft.rfft(x8), n) * (n / len(x8))  # clean 8k -> 16k upsample


def dropouts(x: np.ndarray, rng: np.random.Generator, fraction: float = 0.05) -> np.ndarray:
    y = x.copy()
    target = int(len(x) * fraction)
    covered = 0
    mask = np.zeros(len(x), dtype=bool)
    guard = 0
    while covered < target and guard < 1000:
        guard += 1
        n = int(rng.integers(int(0.060 * SR), int(0.120 * SR) + 1))
        s = int(rng.integers(0, max(1, len(x) - n)))
        mask[s:s + n] = True
        covered = int(mask.sum())
    y[mask] = 0.0
    return y


def normalise(x: np.ndarray, peak: float = 0.95) -> np.ndarray:
    m = float(np.max(np.abs(x))) if len(x) else 0.0
    return x * (peak / m) if m > peak else x


def make_condition(clean: np.ndarray, condition: str, key: str, files: list[np.ndarray]) -> np.ndarray:
    if condition == "quiet":
        return normalise(clean)
    if condition == "phone":
        return normalise(phone(clean))
    snr = {"phone_tv": 10.0, "phone_loud": 3.0}[condition]
    mixed = mix_snr(clean, background(len(clean), key + condition, files), snr)  # noise BEFORE band-pass
    y = phone(normalise(mixed))
    if condition == "phone_loud":
        y = dropouts(y, np.random.default_rng(SEED + zlib.crc32((key + "drop").encode())))
    return normalise(y)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clips", type=Path, default=CLIPS)
    args = ap.parse_args(argv)
    sources = sorted((args.clips / "clean").glob("*.wav"))
    if not sources:
        print(f"No clips in {args.clips / 'clean'}. Run placeholder_voices.py or add recordings.")
        return 1
    files = load_background_files()
    src = noise_source()
    for f in sources:
        clean = ffmpeg_to_pcm(f)
        for cond in ["quiet", "phone", "phone_tv", "phone_loud"]:
            write_wav(args.clips / cond / f.name, make_condition(clean, cond, f.stem, files))
    (args.clips / "noise_source.json").write_text(json.dumps({"noise_source": src}))
    print(f"Made 4 versions of {len(sources)} clips. Background: {src}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
