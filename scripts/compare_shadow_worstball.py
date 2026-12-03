"""Compare shadow replays of the same rosters under different rulesets. No network.

Usage:
    .venv/Scripts/python.exe scripts/compare_shadow_worstball.py --base shadow_surfeit_2026 \
        --other shadow_surfeit_2026_v0.3 --other shadow_surfeit_2026_v0.4_balanced ...

Reads only stored runs (current run per week). For each ruleset: team-week
mean, SD and share of negative scores, matchups whose winner differs from
the base, standings after the last common week, and the representative weeks
with the most flips. Writes data/worstball/reports/shadow-comparison.md.
"""
from __future__ import annotations

import argparse
import statistics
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


def week_rows(con, cid):
    out = {}
    for r in con.execute("SELECT r.week, r.status, t.roster_id, t.team_name, t.points, t.result, t.opponent_roster_id "
                         "FROM week_current c JOIN score_runs r ON r.run_id=c.run_id JOIN team_results t "
                         "ON t.run_id=c.run_id WHERE c.competition_id=?", (cid,)):
        out.setdefault(r["week"], {})[r["roster_id"]] = dict(r)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--other", action="append", required=True)
    a = ap.parse_args()
    con = db.connect()
    cfgs = [pl.load_config(n) for n in [a.base] + a.other]
    data = {c["competition_id"]: week_rows(con, c["competition_id"]) for c in cfgs}
    base = cfgs[0]["competition_id"]
    base_name = cfgs[0]["ruleset"].split("/")[-1]
    weeks = sorted(set.intersection(*(set(d) for d in data.values())))
    L = ["# Shadow replays: the same Surfeit 2026 rosters under each ruleset", "",
         f"Weeks {weeks[0]}-{weeks[-1]} (week {weeks[-1]} may be provisional). SHADOW: none of these are official "
         "results. The v0.4 replays also use the points_first lineup objective.", "",
         "| Ruleset (competition) | lineup | team-week mean | SD | negative team-weeks | winners differing from " + base_name + " |",
         "|---|---|---|---|---|---|"]
    flips_by_week = {}
    for c in cfgs:
        cid = c["competition_id"]
        pts = [float(t["points"]) for w in weeks for t in data[cid][w].values()]
        flips = []
        for w in weeks:
            for rid, t in data[cid][w].items():
                b = data[base][w].get(rid)
                if cid != base and b and t["result"] == "W" and b["result"] != "W":
                    flips.append((w, t["team_name"], t["opponent_roster_id"]))
        flips_by_week[cid] = flips
        L.append(f"| {c['ruleset']} ({cid}) | {c.get('lineup_objective', 'filled_first')} | "
                 f"{statistics.fmean(pts):+.2f} | {statistics.pstdev(pts):.2f} | "
                 f"{sum(p < 0 for p in pts) / len(pts):.0%} | "
                 f"{'-' if cid == base else f'{len(flips)} of {len(weeks) * len(data[cid][weeks[0]]) // 2}'} |")
    L += ["", f"## Standings after week {weeks[-1]}", ""]
    header = "| # | " + " | ".join(c["ruleset"].split("/")[-1] for c in cfgs) + " |"
    L += [header, "|---|" + "---|" * len(cfgs)]
    tables = []
    for c in cfgs:
        res = comp.season_results(con, c["competition_id"], through_week=weeks[-1],
                                  regular_weeks=c.get("regular_season_weeks"))
        rec = sd.compute_standings(res, median_game=False)
        names = {str(rid): t["team_name"] for rid, t in data[c["competition_id"]][weeks[-1]].items()}
        tables.append([f"{names.get(k, k).split(' (')[0]} {rec[k].wins}-{rec[k].losses}" for k in sd.seed_order(rec)])
    for i in range(len(tables[0])):
        L.append(f"| {i + 1} | " + " | ".join(t[i] for t in tables) + " |")
    L += ["", "## Representative weeks (most winners changed vs " + base_name + ")", ""]
    for c in cfgs[1:]:
        cid = c["competition_id"]
        counts = {}
        for w, _, _ in flips_by_week[cid]:
            counts[w] = counts.get(w, 0) + 1
        if not counts:
            L.append(f"- {c['ruleset']}: no winner changed")
            continue
        w = max(counts, key=lambda k: (counts[k], -k))
        L.append(f"- {c['ruleset']}: week {w}, {counts[w]} game(s) changed:")
        for ww, team, opp in flips_by_week[cid]:
            if ww == w:
                t, o = data[cid][w], data[base][w]
                rid = next(r for r, x in t.items() if x["team_name"] == team)
                L.append(f"  - {team.split(' (')[0]} {rp.signed(Decimal(t[rid]['points']))} beat "
                         f"{t[opp]['team_name'].split(' (')[0]} {rp.signed(Decimal(t[opp]['points']))}; under {base_name} "
                         f"{rp.signed(Decimal(o[rid]['points']))} vs {rp.signed(Decimal(o[opp]['points']))}")
    out = rp.REPORTS_DIR / "shadow-comparison.md"
    rp.safe_output_path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
