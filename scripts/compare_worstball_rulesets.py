"""Grade Worst Ball rulesets side by side on the same population. No network.

Usage:
    .venv/Scripts/python.exe scripts/compare_worstball_rulesets.py
    .venv/Scripts/python.exe scripts/compare_worstball_rulesets.py --leagues 4 --out data/worstball/backtests/x

For every ruleset: the 24-check acceptance matrix, the original seven
calibration bands, the three revised bands (reported beside them, never
replacing them), and the proposed volume criteria V1-V8, on 2022-24
(tuning seasons), 2025 and 2026 to date. Disclosure printed in the report:
2025 was used to evaluate v0.3 and 2026 has been looked at, so neither is a
clean holdout. Takes a while; run it in the background.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.nfl_stats.sources import WB_DATA_DIR
from leaguepage.worstball import acceptance
from leaguepage.worstball import backtest as bt
from leaguepage.worstball import calibration as cb
from leaguepage.worstball import rules
from leaguepage.worstball import volume_criteria as vcr

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CAND = rules.RULES_DIR / "candidates"
RULESETS = {
    "v0.2 (shadow, current)": rules.RULES_DIR / "balanced_v0.2.json",
    "v0.3 candidate": CAND / "balanced_v0.3_candidate.json",
    "opportunity seed": CAND / "opportunity_seed_v0.4.json",
    "BALANCED v0.4": CAND / "balanced_v0.4_candidate.json",
    "VOLUME v0.4": CAND / "volume_v0.4_candidate.json",
    "DISASTER v0.4": CAND / "disaster_v0.4_candidate.json",
}
PERIODS = {"2022-24": [2022, 2023, 2024], "2025": [2025], "2026": [2026]}
ORIGINAL = ("vor_parity", "negatives", "volume", "spread", "qb_weight", "kdst_weight", "predictable")
REVISED = ("spread_streaming", "volume_strict", "predictable_skill")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--leagues", type=int, default=6, help="simulated leagues per season")
    ap.add_argument("--out")
    a = ap.parse_args()
    out = Path(a.out) if a.out else WB_DATA_DIR / "backtests" / f"ruleset-compare-{date.today().isoformat()}"
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    loaded = {name: rules.load_ruleset(str(path)) for name, path in RULESETS.items()}
    # Balanced v0.4 has every rule id any of these rulesets uses. No 2021 cache: 2022 gets no draft
    # simulation (it needs a prior season), exactly as in the earlier calibration.
    recs = cb.load_population([2022, 2023, 2024, 2025, 2026], loaded["BALANCED v0.4"], "CHARTED")
    print(f"loaded {len(recs)} lines in {time.time() - t0:.0f}s", flush=True)
    for name, rs in loaded.items():
        bad = cb.verify_fast_path(recs, rs)
        if bad:
            raise SystemExit(f"{name}: fast path differs from the engine on {bad} lines")
    prep = vcr.prepare([r for r in recs if r.season >= 2022])
    results, hp_cache = {}, {}
    for name, rs in loaded.items():
        res = {"file": str(RULESETS[name].relative_to(rules.RULES_DIR.parent.parent)), "fingerprint": rs.fingerprint,
               "acceptance_failures": [c["check"] for c in acceptance.failures(rs, "CHARTED")], "periods": {}}
        coefs = cb.coefs(rs)
        for label, seasons in PERIODS.items():
            ev = bt.evaluate(recs, rs, seasons, leagues=a.leagues, half_ppr_cache=hp_cache)
            vc = vcr.evaluate(prep, coefs, seasons)
            res["periods"][label] = {"bands": ev["bands"], "volume_share": ev["volume_share"],
                                     "sim": ev.get("sim"), "sim_streaming": ev.get("sim_streaming"),
                                     "balance": ev["balance"], "volume_criteria": vc}
            b = ev["bands"]
            print(f"{name:24s} {label}: original {b['passed']}/7, revised {b['revised']['passed']}/3, "
                  f"V {len(vc['passed'])}/8  ({time.time() - t0:.0f}s)", flush=True)
        results[name] = res
    (out / "results.json").write_text(json.dumps(results, indent=1, default=str) + "\n", encoding="utf-8")
    (out / "report.md").write_text(report(results), encoding="utf-8")
    print(f"wrote {out}")
    return 0


def _f(x, pct=False):
    if x is None or x != x:
        return "n/a"
    return f"{x:.0%}" if pct else f"{x:.2f}"


def report(results: dict) -> str:
    L = ["# Worst Ball ruleset comparison", "",
         "2022-24 are the tuning seasons. 2025 was used to evaluate v0.3 and 2026 weeks 1-12 have been looked at:",
         "neither is a clean holdout. Volume criteria V1-V8 were drafted after seeing data (PROPOSED, not",
         "pre-registered). Revised bands are reported beside the original seven, never instead of them.", ""]
    L += ["## Summary", "", "| Ruleset | Acceptance | " + " | ".join(
        f"{p} orig/rev/V" for p in PERIODS) + " |", "|---|---|" + "---|" * len(PERIODS)]
    for name, r in results.items():
        cells = []
        for p in PERIODS:
            x = r["periods"][p]
            cells.append(f"{x['bands']['passed']}/7, {x['bands']['revised']['passed']}/3, "
                         f"{len(x['volume_criteria']['passed'])}/8")
        L.append(f"| {name} | {24 - len(r['acceptance_failures'])}/24 | " + " | ".join(cells) + " |")
    for p in PERIODS:
        L += ["", f"## {p}: bands", "", "| Ruleset | " + " | ".join(ORIGINAL + REVISED) +
              " | QB VOR ratio | SD ratio (streaming) |", "|---|" + "---|" * (len(ORIGINAL) + len(REVISED) + 2)]
        for name, r in results.items():
            b = r["periods"][p]["bands"]
            cells = ["pass" if b.get(k) else ("FAIL" if k in b else "n/a") for k in ORIGINAL]
            cells += ["pass" if b["revised"].get(k) else ("FAIL" if k in b["revised"] else "n/a") for k in REVISED]
            L.append(f"| {name} | " + " | ".join(cells) + f" | {_f(b['vor_ratios'].get('QB'))} | "
                     f"{_f(b['revised'].get('spread_streaming_ratio'))} |")
        L += ["", f"## {p}: volume criteria (all four skill positions must pass)", "",
              "| Ruleset | passed | WR break-even | TE break-even | RB V3 gap | WR V3 gap | TE V3 gap | V6 QB |",
              "|---|---|---|---|---|---|---|---|"]
        for name, r in results.items():
            v = r["periods"][p]["volume_criteria"]
            L.append(f"| {name} | {', '.join(v['passed']) or 'none'} | {_f(v['WR']['break_even'])} | "
                     f"{_f(v['TE']['break_even'])} | {_f(v['RB']['V3_gap'])} | {_f(v['WR']['V3_gap'])} | "
                     f"{_f(v['TE']['V3_gap'])} | {_f(v['QB']['V6'], True)} |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
