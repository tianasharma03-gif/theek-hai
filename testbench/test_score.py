import json
import math
import score


def test_clopper_pearson():
    assert abs(score.cp_upper(0, 10) - (1 - 0.05 ** 0.1)) < 1e-12
    assert abs(score.cp_upper(0, 100) - 0.0295) < 1e-3  # near rule of three, 3/100
    assert abs(score.cp_upper(1, 10) - 0.3942) < 1e-3
    assert abs(score.cp_upper(5, 20) - 0.4556) < 2e-3
    assert score.cp_upper(3, 3) == 1.0 and score.cp_upper(0, 0) is None


def test_percentile():
    assert score.percentile([1, 2, 3, 4, 5], 0.5) == 3
    assert abs(score.percentile(list(range(1, 11)), 0.9) - 9.1) < 1e-9
    assert score.percentile([], 0.5) is None


def row(sid, exp, final, st="people", cond="phone", urgent=False, raised=False, err=None, delay=1.0, spk="a"):
    return dict(condition=cond, speaker=spk, speaker_type=st, sentence_id=sid, expected=exp,
                urgent_expected=urgent, final=final, urgent_raised=raised, error=err,
                reply_delay_s=delay, live=final, second=final, noise_source="generated")


def test_group_stats_and_separation():
    rows = [row("s01", "taken", "taken"), row("s02", "missed", "taken", delay=3.0),
            row("s03", "later", "later"), row("s04", "unsure", "unsure", urgent=True, raised=True),
            row("s05", "unsure", "unsure", urgent=True, raised=False),
            row("s06", "missed", None, err="boom", delay=None),
            row("s07", "missed", "missed", st="computer voice", spk="synthetic-lekha")]
    rep = score.build(rows)
    g = {(x["speaker_type"]): x for x in rep["groups"]}
    p, c = g["people"], g["computer voice"]
    assert p["clips"] == 6 and c["clips"] == 1
    assert p["errors"] == 1 and p["dose_correct"] == 4
    assert p["not_taken_clips"] == 4  # s02-s05; errored s06 left out
    assert p["wrongly_taken"] == 1
    assert p["urgent_caught"] == 1 and p["urgent_total"] == 2
    assert p["delay_median_s"] == 1.0 and p["delay_n"] == 5
    kinds = {f["sentence_id"] for f in p["failures"]}
    assert kinds == {"s02", "s05", "s06"}
    assert c["wrongly_taken"] == 0 and c["wrongly_taken_upper95"] is not None


def test_empty_says_no_results(tmp_path):
    assert score.main(["--results", str(tmp_path)]) == 0
    md = (tmp_path / "report.md").read_text()
    assert "No results yet" in md and "%" not in md
    assert json.loads((tmp_path / "report.json").read_text())["groups"] == []


def test_report_states_caveats(tmp_path):
    (tmp_path / "r.jsonl").write_text(json.dumps(row("s01", "taken", "taken", st="computer voice", spk="synthetic-lekha")) + "\n")
    score.main(["--results", str(tmp_path)])
    md = (tmp_path / "report.md").read_text()
    assert "not by people" in md and "cannot prove safety" in md and "1 speaker" in md


def test_retry_replaces_error():
    a = row("s01", "taken", None, err="x")
    b = row("s01", "taken", "taken")
    import tempfile, pathlib
    p = pathlib.Path(tempfile.mkdtemp()) / "r.jsonl"
    p.write_text(json.dumps(a) + "\n" + json.dumps(b) + "\n")
    rows = score.load_rows([p])
    assert len(rows) == 1 and rows[0]["error"] is None
