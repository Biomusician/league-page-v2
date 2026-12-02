"""Calibrate Worst Ball scoring on history: sensitivity, candidate profiles, held-out check. No network.

Usage:
    .venv/Scripts/python.exe scripts/calibrate_worstball.py
    .venv/Scripts/python.exe scripts/calibrate_worstball.py --leagues 6 --out data/worstball/backtests/my-run

Tunes on 2022-2024 only, checks 2025 once as the held-out season, reports
2026 weeks played so far. Writes results.json and report.md under
data/worstball/backtests/calibration-<date>/ and the candidate rulesets to
config/worstball/candidates/ (status EXPERIMENTAL; never the official file).
Takes a few minutes; run it in the background.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.nfl_stats.sources import WB_DATA_DIR
from leaguepage.worstball import backtest as bt
from leaguepage.worstball import calibration as cb
from leaguepage.worstball import rules

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CANDIDATE_DIR = rules.RULES_DIR / "candidates"
POLICIES = {
    "ZERO (inactive scores 0; no rule)": {"policy": "A", "penalty": "0"},
    "A fixed -10": {"policy": "A", "penalty": "-10.00"},
    "B positional": None,   # filled from history below
    "C dynamic (worst starter - 2)": {"policy": "C", "margin": "2.00", "fallback": "-15.00"},
    "D forfeit": {"policy": "D", "margin": "2.00", "fallback": "-15.00"},
}


def clean(x):
    if isinstance(x, float):
        return None if math.isnan(x) or math.isinf(x) else round(x, 4)
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    return x


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--leagues", type=int, default=6, help="simulated leagues per season")
    ap.add_argument("--out")
    a = ap.parse_args()
    out = Path(a.out) if a.out else WB_DATA_DIR / "backtests" / f"calibration-{date.today().isoformat()}"
    from leaguepage.worstball.reports import safe_output_path
    try:
        safe_output_path(out)
    except ValueError as e:
        print(e)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    base = rules.load_ruleset("balanced_v0.2")
    seasons = bt.TUNE + bt.HOLDOUT + bt.REPORT_ONLY
    log("loading 2022-2026 population through the engine")
    recs = cb.load_population(seasons, base)
    mism = cb.verify_fast_path(recs, base)
    log(f"{len(recs)} player/DST games; fast path vs engine mismatches: {mism}")
    if mism:
        print("fast path disagrees with the engine; refusing to calibrate")
        return 1
    res = {"population": len(recs), "fast_path_mismatches": mism, "seasons": {}}
    cache: dict = {}
    for name, ss in (("tune", bt.TUNE), ("holdout", bt.HOLDOUT), ("report", bt.REPORT_ONLY)):
        log(f"baseline on {name} {ss}")
        res["seasons"][name] = bt.evaluate(recs, base, ss, leagues=a.leagues, half_ppr_cache=cache)
    res["stability"] = {"balanced_v0.2": cb.stability(recs, lambda r: cb.fast_score(r, cb.coefs(base))),
                        "half_ppr": cb.stability(recs, lambda r: r.half_ppr)}
    log("sensitivity (2022-2024)")
    sens = bt.sensitivity(recs, base, bt.TUNE)
    res["sensitivity"] = sens
    sd = res["seasons"]["tune"]["sim"]["team_week_sd"]
    res["scenarios"] = bt.scenarios(base, sd)

    log("grid of structural candidates on 2022-2024")
    grid = []
    for knobs, rs in bt.grid_candidates(base):
        ev = bt.evaluate(recs, rs, bt.TUNE, leagues=max(2, a.leagues // 2), half_ppr_cache=cache)
        dist = sum(abs(math.log(r)) for r in ev["bands"]["vor_ratios"].values() if r > 0 and r != float("inf"))
        grid.append({"knobs": knobs, "passed": ev["bands"]["passed"], "vor_distance": dist,
                     "bands": {k: v for k, v in ev["bands"].items() if k != "vor_ratios"}, "key": rs.key})
    grid.sort(key=lambda g: (-g["passed"], g["vor_distance"]))
    res["grid"] = grid
    best_knobs = grid[0]["knobs"]
    log(f"best structural candidate: {best_knobs} ({grid[0]['passed']} bands)")
    sc: dict = {}
    for group, rules_ in (("volume", bt.VOLUME_RULES), ("yards", bt.YARD_RULES), ("k_dst", bt.KICK_DST),
                          ("td", bt.TD_RULES), ("qb", bt.PASS_RULES)):
        for r in rules_:
            sc[r] = sc.get(r, 1.0) * best_knobs[group]
    balanced_next = bt.scaled(base, ruleset_id="balanced", version="0.3.0-candidate",
                              name="Balanced v0.3 candidate", scales=sc)
    candidates = {"balanced_v0.2": base, "balanced_v0.3_candidate": balanced_next,
                  "volume_v0.1": bt.volume_candidate(base), "disaster_v0.1": bt.disaster_candidate(base)}
    res["candidates"] = {}
    for name, rs in candidates.items():
        bad = cb.verify_fast_path(recs, rs)
        if bad:
            print(f"{name}: fast path mismatch {bad}")
            return 1
        res["candidates"][name] = {}
        for split, ss in (("tune", bt.TUNE), ("holdout", bt.HOLDOUT), ("report", bt.REPORT_ONLY)):
            log(f"{name} on {split}")
            res["candidates"][name][split] = bt.evaluate(recs, rs, ss, leagues=a.leagues, half_ppr_cache=cache)
    CANDIDATE_DIR.mkdir(parents=True, exist_ok=True)
    for name, rs in candidates.items():
        if name == "balanced_v0.2":
            continue
        data = rules.to_dict(rs)
        data["status"] = "CANDIDATE"
        data["notes"] = (f"Generated by scripts/calibrate_worstball.py on {date.today().isoformat()} from "
                         "balanced_v0.2. Not approved. See docs/worstball/CALIBRATION.md.")
        (CANDIDATE_DIR / f"{name}.json").write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")

    log("vacancy policies on 2025 (simulated leagues and the empty-roster exploit)")
    c = cb.coefs(base)
    score = lambda r: cb.fast_score(r, c)   # noqa: E731
    # B: per-position 10th percentile of hindsight starters, 2022-2024 (no 2025 information)
    pb = cb.pools([r for r in recs if r.season in bt.TUNE])
    pos_pen = {}
    for pos in cb.POSITIONS:
        xs = sorted(score(r) for pm in pb.values() for r in pm.get(pos, []))
        pos_pen[pos] = f"{xs[int(0.1 * (len(xs) - 1))]:.2f}" if xs else "-10.00"
    POLICIES["B positional"] = {"policy": "B", "penalties": pos_pen}
    res["vacancy"] = {}
    for name, pol in POLICIES.items():
        sim = cb.simulate_season(recs, 2025, score, leagues=a.leagues, vacancy_policy=pol)
        res["vacancy"][name] = {"policy": pol, "sim": sim,
                                "empty_roster_win_rate": cb.empty_roster_exploit(recs, 2025, score, pol,
                                                                                 leagues=max(2, a.leagues // 2))}
    (out / "results.json").write_text(json.dumps(clean(res), indent=1), encoding="utf-8")
    (out / "report.md").write_text(render(res), encoding="utf-8")
    log(f"wrote {out}")
    return 0


def f2(x):
    return "n/a" if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))) else f"{x:.2f}"


def pct(x):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.0f}%"


def render(res: dict) -> str:
    L = ["# Worst Ball calibration", "",
         f"Population: {res['population']} player/DST games, 2022-2026 REG. Fast path = engine on every line "
         f"(mismatches: {res['fast_path_mismatches']}). HINDSIGHT starters for balance; simulated drafts use "
         "prior-season data only.", ""]
    for name, ev in res["seasons"].items():
        L += [f"## Balanced v0.2, {name} {ev['seasons']}", "",
              "| Pos | top-12 mean | top-24 mean | replacement | VOR share | half-PPR VOR share | neg. starters | corr w/ half-PPR |",
              "|---|---|---|---|---|---|---|---|"]
        for p in cb.POSITIONS:
            b, h = ev["balance"][p], ev["half_ppr"]["balance"][p]
            L.append(f"| {p} | {f2(b['top12_mean'])} | {f2(b['top24_mean'])} | {f2(b['replacement_mean'])} | "
                     f"{pct(b['vor_share'])} | {pct(h['vor_share'])} | {pct(b['negative_share_starters'])} | "
                     f"{f2(ev['corr_half_ppr'][p])} |")
        L.append(f"FLEX: {', '.join(f'{k} {pct(v)}' for k, v in ev['balance']['FLEX'].items())} "
                 f"(half-PPR: {', '.join(f'{k} {pct(v)}' for k, v in ev['half_ppr']['balance']['FLEX'].items())})")
        if ev.get("sim"):
            s, hs = ev["sim"], ev["half_ppr"]["sim"]
            L.append(f"Simulated team-week: mean {f2(s['team_week_mean'])}, SD {f2(s['team_week_sd'])} "
                     f"(half-PPR {f2(hs['team_week_sd'])}); median margin {f2(s['margin_median'])}; "
                     f"games within 1 pt {pct(s['close_le1'])}, within 2 {pct(s['close_le2'])}; "
                     f"vacancy rate {pct(s['vacancy_rate'])}.")
        L.append(f"Top weekly RB/WR/TE scores from the usage pool: {pct(ev['volume_share'])}. Bands passed: "
                 f"{ev['bands']['passed']} ({', '.join(k for k, v in ev['bands'].items() if v is True)}).")
        L.append("")
    L += ["## Category variance shares (tuning seasons)", ""]
    cats = res["seasons"]["tune"]["categories"]
    L.append("| Pos | " + " | ".join(rules.CATEGORY_LABELS[c] for c in rules.CATEGORIES) + " |")
    L.append("|---|" + "---|" * len(rules.CATEGORIES))
    for p, cs in cats.items():
        L.append(f"| {p} | " + " | ".join(f"{pct(cs[c]['variance_share'])} (mean {f2(cs[c]['mean'])})"
                                         for c in rules.CATEGORIES) + " |")
    L += ["", "## Sensitivity (top 12 by VOR-share shift, 2022-2024)", "",
          "| Rule | step | max VOR share shift (pp) | max negative-share shift (pp) | FLEX RB shift (pp) |",
          "|---|---|---|---|---|"]
    for s in sorted(res["sensitivity"], key=lambda s: -s["max_vor_share_shift_pp"])[:12]:
        L.append(f"| {s['rule']} | {s['step']:+.0%} | {f2(s['max_vor_share_shift_pp'])} | "
                 f"{f2(s['max_negative_share_shift_pp'])} | {f2(s['flex_rb_shift_pp'])} |")
    negligible = sorted({s["rule"] for s in res["sensitivity"]} - {s["rule"] for s in res["sensitivity"]
                                                                    if s["max_vor_share_shift_pp"] >= 0.5})
    L.append(f"\nNegligible (< 0.5 pp at +/-50%): {', '.join(negligible)}")
    L += ["", "## Scenarios (Balanced v0.2)", ""]
    for s in res["scenarios"]:
        L.append(f"- {s['scenario']}: {s['points']:+.2f} points ({f2(s['share_of_team_week_sd'])} team-week SDs)")
    L += ["", "## Candidates", "", "| Candidate | split | bands passed | QB/RB/WR/TE/K/DST VOR share | team SD | volume |",
          "|---|---|---|---|---|---|"]
    for name, splits in res["candidates"].items():
        for split, ev in splits.items():
            vs = "/".join(pct(ev["balance"][p]["vor_share"]) for p in cb.POSITIONS)
            L.append(f"| {name} | {split} | {ev['bands']['passed']} | {vs} | "
                     f"{f2(ev.get('sim', {}).get('team_week_sd'))} | {pct(ev['volume_share'])} |")
    L += ["", "## Vacancy policies (2025, simulated leagues)", "",
          "| Policy | team mean | team SD | vacancy rate | empty-roster team win rate |", "|---|---|---|---|---|"]
    for name, v in res["vacancy"].items():
        L.append(f"| {name} | {f2(v['sim']['team_week_mean'])} | {f2(v['sim']['team_week_sd'])} | "
                 f"{pct(v['sim']['vacancy_rate'])} | {pct(v['empty_roster_win_rate'])} |")
    L += ["", "## Stability (season-to-season ppg correlation, >= 8 games)", ""]
    for p in cb.POSITIONS:
        a, h = res["stability"]["balanced_v0.2"][p], res["stability"]["half_ppr"][p]
        L.append(f"- {p}: Worst Ball r={f2(a['r'])} ({a['pairs']} pairs), half-PPR r={f2(h['r'])}")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
