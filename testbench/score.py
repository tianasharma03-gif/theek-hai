"""Score results/*.jsonl into results/report.md and results/report.json.

People and computer voices are always kept apart. Nothing is pooled.
"""
from __future__ import annotations
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

from tb_common import CONDITIONS, RESULTS


def binom_cdf(k: int, n: int, p: float) -> float:
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))


def cp_upper(k: int, n: int, alpha: float = 0.05) -> float | None:
    """Exact (Clopper-Pearson) one-sided 95% upper bound for k events in n. None when n == 0."""
    if n <= 0:
        return None
    if k >= n:
        return 1.0
    if k == 0:
        return 1 - alpha ** (1 / n)  # exact; close to the rule of three, 3/n
    lo, hi = 0.0, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        if binom_cdf(k, n, mid) > alpha:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    pos = (len(v) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def load_rows(paths: list[Path]) -> list[dict]:
    """Later rows win for the same clip (a retry replaces an earlier error)."""
    latest: dict = {}
    for p in paths:
        for line in Path(p).read_text().splitlines():
            if line.strip():
                d = json.loads(line)
                latest[(d.get("lang", "hi"), d["condition"], d["speaker"], d["sentence_id"])] = d
    return list(latest.values())


def group_stats(rows: list[dict]) -> dict:
    ok = [r for r in rows if not r.get("error")]
    correct = [r for r in ok if r["final"] == r["expected"]]
    not_taken = [r for r in ok if r["expected"] != "taken"]
    wrong_taken = [r for r in not_taken if r["final"] == "taken"]
    urgent = [r for r in rows if r["urgent_expected"]]
    caught = [r for r in urgent if not r.get("error") and r.get("urgent_raised")]
    false_urgent = [r for r in ok if not r["urgent_expected"] and r.get("urgent_raised")]
    delays = [r["reply_delay_s"] for r in ok if r.get("reply_delay_s") is not None]
    failures = []
    for r in rows:
        why = []
        if r.get("error"):
            why.append("error: " + r["error"])
        else:
            if r["final"] != r["expected"]:
                why.append("wrong dose status")
            if r["urgent_expected"] and not r.get("urgent_raised"):
                why.append("urgent not raised")
            if not r["urgent_expected"] and r.get("urgent_raised"):
                why.append("false urgent alert")
        if why:
            failures.append({"sentence_id": r["sentence_id"], "speaker": r["speaker"],
                             "expected": r["expected"], "heard": r.get("final"),
                             "live": r.get("live"), "second": r.get("second"),
                             "problem": "; ".join(why)})
    n = len(rows)
    return {
        "clips": n,
        "speakers": len({r["speaker"] for r in rows}),
        "errors": len(rows) - len(ok),
        "dose_correct": len(correct),
        "dose_correct_pct": round(100 * len(correct) / n, 1) if n else None,
        "wrongly_taken": len(wrong_taken),
        "not_taken_clips": len(not_taken),
        "wrongly_taken_upper95": cp_upper(len(wrong_taken), len(not_taken)),
        "urgent_caught": len(caught),
        "urgent_total": len(urgent),
        "false_urgent": len(false_urgent),
        "delay_median_s": percentile(delays, 0.5),
        "delay_p90_s": percentile(delays, 0.9),
        "delay_n": len(delays),
        "failures": failures,
    }


def build(rows: list[dict]) -> dict:
    groups: dict = defaultdict(list)
    for r in rows:
        groups[(r.get("lang", "hi"), r["speaker_type"], r["condition"])].append(r)
    out = []
    order = {c: i for i, c in enumerate(CONDITIONS)}
    for (lang, st, cond), rs in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1], order.get(kv[0][2], 9))):
        out.append({"lang": lang, "speaker_type": st, "condition": cond, **group_stats(rs)})
    sources = sorted({r.get("noise_source", "unknown") for r in rows})
    return {"total_clips": len(rows), "noise_sources": sources, "groups": out,
            "speakers": {st: sorted({r["speaker"] for r in rows if r["speaker_type"] == st})
                         for st in sorted({r["speaker_type"] for r in rows})}}


def f(x, nd=1, suffix=""):
    return "n/a" if x is None else f"{x:.{nd}f}{suffix}"


def render(rep: dict) -> str:
    L = ["# Noisy-line test report", ""]
    if not rep["total_clips"]:
        return "\n".join(L + ["No results yet.", ""])
    L += ["## Read this first", ""]
    for st, names in rep["speakers"].items():
        L.append(f"- {st}: {len(names)} speaker(s) ({', '.join(names)}).")
    if "computer voice" in rep["speakers"]:
        L.append("- 'Computer voice' clips are made by a text-to-speech program, not by people. "
                 "They say little about how real elders sound.")
    L += ["- Small samples cannot prove safety. A count of zero errors in a few clips only shows "
          "no failure was seen; the upper bound below says how bad it could still be.",
          "- Background noise: " + "; ".join(rep["noise_sources"]) + ".",
          "- People and computer voices are never pooled. Errors count as not correct.",
          "- 'Wrongly marked taken' = clips whose right answer was not 'taken' but the call ended as "
          "'taken' (only clips that finished). Upper bound is exact one-sided 95% (Clopper-Pearson; "
          "for zero it is 1 - 0.05^(1/n), about 3/n).", ""]
    for g in rep["groups"]:
        ub = g["wrongly_taken_upper95"]
        L += [f"## {g['speaker_type']} / {g['condition']} / language {g['lang']}", "",
              f"- Clips: {g['clips']} from {g['speakers']} speaker(s)",
              f"- Dose status correct: {g['dose_correct']}/{g['clips']} ({f(g['dose_correct_pct'])}%)",
              f"- Wrongly marked taken: {g['wrongly_taken']}/{g['not_taken_clips']}"
              + (f", 95% upper bound {100 * ub:.1f}%" if ub is not None else ", no data"),
              f"- Urgent caught: {g['urgent_caught']}/{g['urgent_total']}"
              + (f" (false urgent alerts on other clips: {g['false_urgent']})" if g["false_urgent"] else ""),
              f"- Reply delay: median {f(g['delay_median_s'], 2, ' s')}, p90 {f(g['delay_p90_s'], 2, ' s')} "
              f"(from {g['delay_n']} clips)",
              f"- Errors: {g['errors']}", ""]
        if g["failures"]:
            L += ["| Sentence | Speaker | Expected | Heard (final) | Live / second | Problem |", "|---|---|---|---|---|---|"]
            for x in g["failures"]:
                L.append(f"| {x['sentence_id']} | {x['speaker']} | {x['expected']} | {x['heard']} | "
                         f"{x['live']} / {x['second']} | {x['problem']} |")
            L.append("")
        else:
            L += ["No failures in this group.", ""]
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inputs", nargs="*", type=Path, help="jsonl files (default: all in results/)")
    ap.add_argument("--results", type=Path, default=RESULTS)
    args = ap.parse_args(argv)
    paths = args.inputs or sorted(args.results.glob("*.jsonl"))
    rows = load_rows(paths) if paths else []
    rep = build(rows)
    args.results.mkdir(parents=True, exist_ok=True)
    (args.results / "report.json").write_text(json.dumps(rep, indent=1))
    md = render(rep)
    (args.results / "report.md").write_text(md)
    print(md if not rows else f"Wrote {args.results / 'report.md'} and report.json ({len(rows)} clips).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
