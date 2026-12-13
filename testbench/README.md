# Noisy-line bench (Task D)

Checks how the call agent copes with Hindi replies on a bad phone line. Results are only as good as the clips: computer voices are a smoke test, not evidence about real elders.

**Cost warning.** Every clip is one real call. In live mode each call uses the Gemini voice model and costs money. Start with `--limit 3`. More than 20 calls needs `--yes`. The run also **resets the server to the "week" sample data and deletes local demo data**; it needs `--yes-reset` (or typing yes).

## Steps (from the project folder)
1. Start the backend in **live** mode (not rehearsal). The runner refuses rehearsal mode or a server that is not ready.
2. Make clips: `.venv/bin/python testbench/placeholder_voices.py` (computer voice, macOS only) and/or add recordings to `testbench/clips/clean/`.
3. Make the four line conditions: `.venv/bin/python testbench/make_noise.py`. Put real background recordings (TV, street, kitchen) in `testbench/noise/*.wav` if you have them; otherwise generated noise is used and the report says so.
4. Try a few calls: `.venv/bin/python testbench/run.py --limit 3 --conditions quiet --yes-reset`
5. Full run: `.venv/bin/python testbench/run.py --yes --yes-reset`. Options: `--server`, `--conditions quiet,phone,phone_tv,phone_loud`, `--speakers`, `--sentences s01,s04`, `--limit`, `--run NAME`, `--resume` (skips clips done without error).
6. Report: `.venv/bin/python testbench/score.py` writes `testbench/results/report.md` and `report.json`.

Tests (no server or money needed): `.venv/bin/python -m pytest testbench -q`

## Recording real people
- Get consent first. Say what the clips are for, that they may be shared with the judges or not, and that they can ask to have them deleted. Do not record anyone who is unsure. Do not use real names in file names.
- Include speakers over 60. That is who the product is for.
- Use the phone's voice recorder, in a normal room. Each person reads the 30 lines in `sentences.json` (Hindi, Devanagari or Roman), one clip per line, a short pause before and after.
- File names: `<speaker>__<sentence_id>.wav`, for example `p01-woman-68__s04.wav`. Use a code for the speaker, never `synthetic-` (that prefix marks computer voices). Any format ffmpeg reads is fine if renamed `.wav`; convert m4a first: `ffmpeg -i in.m4a out.wav`.
- Put them in `testbench/clips/clean/`, then run `make_noise.py`.
- Bengali lines are in `sentences_bn.json`. They need checking by a native speaker before use. Run with `--sentences-file testbench/sentences_bn.json --lang bn`.

## What the numbers mean
People and computer voices are reported separately. Small samples cannot prove safety. "Wrongly marked taken" is the number that matters most: a clip whose right answer was not "taken" but ended as "taken".
