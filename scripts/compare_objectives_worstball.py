"""Same rosters, same ruleset, two lineup objectives: what changes? No network.

Usage:
    .venv/Scripts/python.exe scripts/compare_objectives_worstball.py \
        --filled shadow_surfeit_2026 --points shadow_surfeit_2026_points_first

Reads stored runs only. Reports filled slots, vacancies, lineups that differ,
score and result changes, standings, and every DELIBERATE vacancy: a slot
left empty under points_first although an eligible player who played sat on
the bench. Writes data/worstball/reports/objective-comparison.md.
"""
from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.worstball import competition as comp
from leaguepage.worstball import db
from leaguepage.worstball import pipeline as pl
from leaguepage.worstball import reports as rp
from leaguepage.worstball import standings as sd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def week(con, cid, w):
    run = comp.current_run(con, cid, w)
    teams = {r["roster_id"]: dict(r) for r in con.execute("SELECT * FROM team_results WHERE run_id=?", (run["run_id"],))}
    lineups: dict = {}
    for r in con.execute("SELECT * FROM lineups WHERE run_id=? ORDER BY roster_id, slot_index", (run["run_id"],)):
        lineups.setdefault(r["roster_id"], []).append((r["slot"], r["sleeper_id"], Decimal(r["points"])))
    players = {(r["roster_id"], r["sleeper_id"]): r for r in
               con.execute("SELECT * FROM player_scores WHERE run_id=?", (run["run_id"],))}
    return teams, lineups, players


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--filled", required=True)
    ap.add_argument("--points", required=True)
    a = ap.parse_args()
    cf, cp = pl.load_config(a.filled), pl.load_config(a.points)
    elig = {k: set(v) for k, v in cp["slot_eligibility"].items()}
    con = db.connect()
    weeks = sorted(set(comp.week_statuses(con, cf["competition_id"])) & set(comp.week_statuses(con, cp["competition_id"])))
    tot = {"team_weeks": 0, "lineups_differ": 0, "score_changes": 0, "flips": 0, "vac_f": 0, "vac_p": 0,
           "deliberate": [], "fillable_left_empty": []}
    examples = []
    for w in weeks:
        tf, lf, _ = week(con, cf["competition_id"], w)
        tp, lp, pp = week(con, cp["competition_id"], w)
        for rid in sorted(tf):
            tot["team_weeks"] += 1
            vf = sum(1 for s in lf[rid] if s[1] is None)
            vp = sum(1 for s in lp[rid] if s[1] is None)
            tot["vac_f"] += vf
            tot["vac_p"] += vp
            if [s[:2] for s in lf[rid]] != [s[:2] for s in lp[rid]]:
                tot["lineups_differ"] += 1
            if tf[rid]["points"] != tp[rid]["points"]:
                tot["score_changes"] += 1
                examples.append((w, tf[rid]["team_name"], Decimal(tf[rid]["points"]), Decimal(tp[rid]["points"]),
                                 vf, vp, tf[rid]["result"], tp[rid]["result"]))
            if tf[rid]["result"] != tp[rid]["result"]:
                tot["flips"] += 1
            if vp > vf:
                # filled_first proves a fuller lineup existed: points_first chose to leave a slot empty
                nm = lambda sid: f"{pp[(rid, sid)]['name']} {rp.signed(Decimal(pp[(rid, sid)]['total']))}"                     if sid else "EMPTY"   # noqa: E731
                tot["fillable_left_empty"].append((w, tp[rid]["team_name"], vf, vp, Decimal(tf[rid]["points"]),
                                                   Decimal(tp[rid]["points"]),
                                                   [(x[0], nm(x[1])) for x in lf[rid]],
                                                   [(x[0], nm(x[1])) for x in lp[rid]]))
            starters = {s[1] for s in lp[rid] if s[1]}
            for slot, sid, pts in lp[rid]:
                if sid is not None:
                    continue
                bench = [p for (r, s), p in pp.items() if r == rid and s not in starters
                         and p["participation"] == "PLAYED" and p["total"] is not None
                         and set((p["positions"] or "").split(",")) & elig[slot]]
                if bench:
                    tot["deliberate"].append((w, tp[rid]["team_name"], slot, pts,
                                              [(b["name"], Decimal(b["total"])) for b in bench]))
    L = ["# Lineup objectives on the same rosters: filled_first vs points_first", "",
         f"Rosters: The Surfeit 2026 (shadow), weeks {weeks[0]}-{weeks[-1]}, ruleset {cf['ruleset']} in both. "
         "SHADOW: not official results.", "",
         f"- team-weeks: {tot['team_weeks']}",
         f"- lineups that differ: {tot['lineups_differ']}",
         f"- team scores that differ: {tot['score_changes']}",
         f"- results that differ: {tot['flips']}",
         f"- vacancies: filled_first {tot['vac_f']}, points_first {tot['vac_p']}",
         f"- a fillable slot left empty (points_first has more vacancies than a full lineup needed): "
         f"{len(tot['fillable_left_empty'])}",
         f"- of those, an eligible benched player could have filled the empty slot directly: "
         f"{len(tot['deliberate'])}", "", "## Every team-week whose score changed", ""]
    for w, team, a_, b_, vf, vp, rf, rp_ in examples:
        L.append(f"- week {w} {team}: {rp.signed(a_)} -> {rp.signed(b_)} (vacancies {vf} -> {vp}; result {rf} -> {rp_})")
    L += ["", "## Fillable slots left empty under points_first", ""]
    for w, team, vf, vp, a_, b_, lf_, lp_ in tot["fillable_left_empty"]:
        diff = [f"{x[0]} {x[1]} -> {y[1]}" for x, y in zip(lf_, lp_) if x[1] != y[1]]
        L.append(f"- week {w} {team}: {rp.signed(a_)} -> {rp.signed(b_)}; " + "; ".join(diff))
    L += ["", "## Empty slots with an eligible benched player", ""]
    for w, team, slot, pts, bench in tot["deliberate"]:
        L.append(f"- week {w} {team}: {slot} left empty at {rp.signed(pts)}; benched eligible: "
                 + ", ".join(f"{n} {rp.signed(x)}" for n, x in bench))
    L += ["", "## Standings after the last week", "", "| # | filled_first | points_first |", "|---|---|---|"]
    tables = []
    for c in (cf, cp):
        res = comp.season_results(con, c["competition_id"], through_week=weeks[-1],
                                  regular_weeks=c.get("regular_season_weeks"))
        rec = sd.compute_standings(res, median_game=False)
        tables.append([f"{k} {rec[k].wins}-{rec[k].losses}" for k in sd.seed_order(rec)])
    names = {str(r): t["team_name"].split(" (")[0] for r, t in week(con, cf["competition_id"], weeks[-1])[0].items()}
    for i in range(len(tables[0])):
        f_, p_ = tables[0][i].split(" ", 1), tables[1][i].split(" ", 1)
        L.append(f"| {i + 1} | {names.get(f_[0], f_[0])} {f_[1]} | {names.get(p_[0], p_[0])} {p_[1]} |")
    out = rp.REPORTS_DIR / "objective-comparison.md"
    rp.safe_output_path(out)
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[:12]))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
