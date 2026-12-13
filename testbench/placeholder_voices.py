"""Make computer-voice clips with macOS `say -v Lekha` (Hindi). These are NOT people."""
from __future__ import annotations
import argparse
import subprocess
import tempfile
from pathlib import Path

from tb_common import CLIPS, load_sentences

SPEAKER = "synthetic-lekha"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--clips", type=Path, default=CLIPS)
    ap.add_argument("--sentences", type=Path, default=None)
    ap.add_argument("--field", default="devanagari", help="text field to speak (default devanagari)")
    ap.add_argument("--force", action="store_true", help="redo clips that exist")
    args = ap.parse_args(argv)
    out_dir = args.clips / "clean"
    out_dir.mkdir(parents=True, exist_ok=True)
    made = 0
    for s in load_sentences(args.sentences):
        out = out_dir / f"{SPEAKER}__{s['id']}.wav"
        if out.exists() and not args.force:
            continue
        with tempfile.TemporaryDirectory() as td:
            aiff = Path(td) / "a.aiff"
            subprocess.run(["say", "-v", "Lekha", "-o", str(aiff), s[args.field]], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(aiff), "-ac", "1", "-ar", "16000", str(out)], check=True)
        made += 1
    print(f"Made {made} computer-voice clips in {out_dir} (speaker '{SPEAKER}'). These are not people.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
