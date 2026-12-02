"""Season features for a Worst Ball competition: Competence Tax Receipt,
Employment Premium, Liability Wire, Mirror categories, record book. No network.

Usage:
    .venv/Scripts/python.exe scripts/features_worstball.py --league shadow_surfeit_2026 --through-week 12

Writes data/worstball/reports/<competition>/season-features-week-NN.md
(gitignored). Retrospective only: nothing here is a projection.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.worstball import calibration as cb
from leaguepage.worstball import competition as comp
from leaguepage.worstball import db, features
from leaguepage.worstball import pipeline as pl
from leaguepage.worstball import reports as rp
from leaguepage.worstball import rules

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--league", required=True)
    ap.add_argument("--through-week", type=int, required=True)
    a = ap.parse_args()
    cfg = pl.load_config(a.league)
    cid, wk = cfg["competition_id"], a.through_week
    rs = rules.load_ruleset(cfg["ruleset"])
    con = db.connect()
    run = comp.current_run(con, cid, wk)
    if run is None:
        print(f"{cid} week {wk} is not scored")
        return 1
    ident = json.loads(run["source_revisions_json"]).get("identity", {})
    locks = comp.load_locks(con, cid, wk)
    rostered = {ident.get(p["sleeper_id"]) for lk in locks.values() for p in lk["players"]} - {None}
    rostered |= {p["sleeper_id"] for lk in locks.values() for p in lk["players"]}   # DST ids are team codes
    starters: dict = {}
    for r in con.execute(
            "SELECT p.positions, l.points FROM week_current c JOIN score_runs s ON s.run_id=c.run_id "
            "JOIN lineups l ON l.run_id=c.run_id JOIN player_scores p ON p.run_id=l.run_id "
            "AND p.roster_id=l.roster_id AND p.sleeper_id=l.sleeper_id WHERE c.competition_id=? AND s.week<=?",
            (cid, wk)):
        starters.setdefault((r["positions"] or "").split(",")[0], []).append(float(r["points"]))
    starter_mean = {p: statistics.fmean(v) for p, v in starters.items() if v}
    recs = [r for r in cb.load_population([cfg["season"]], rs, cfg["profile"]) if r.week <= wk]
    c = cb.coefs(rs)
    score = lambda r: cb.fast_score(r, c)   # noqa: E731
    sgn = lambda x: rp.signed(Decimal(str(round(x, 2))))   # noqa: E731
    L = [f"# Season features: {cfg.get('name', cid)} through week {wk}", "",
         f"Ruleset {rs.key} ({rs.fingerprint[:12]}), {cfg['profile']}. {cfg['label']}. Retrospective, not a projection.",
         "", "## Competence Tax Receipt (points surrendered to productive football)", ""]
    for t in features.competence_tax_receipt(con, cid, wk):
        top = "; ".join(f"{n} {rp.signed(v)}" for n, v in t["starters"])
        L.append(f"- {t['team']}: {rp.signed(t['total_tax'])} (touchdowns {rp.signed(t['td'])}, "
                 f"production {rp.signed(t['competence'])}). Biggest: {top}")
    L += ["", "## Employment Premium (top 5 per position; value only in weeks a player beat a typical bench option)",
          "", "| Pos | Player | EP | per scheduled week | availability | ppg | exposure |", "|---|---|---|---|---|---|---|"]
    ep = features.employment_premium(recs, score, cfg["season"])
    for pos in features.SKILL:
        for x in [e for e in ep if e["pos"] == pos][:5]:
            L.append(f"| {pos} | {x['name']} ({x['team']}) | {x['ep']:.1f} | {x['epv']:.2f} | "
                     f"{x['games']}/{x['scheduled']} | {sgn(x['ppg'])} | {x['exposure']:.1f} |")
    L += ["", f"## Liability Wire (unrostered at the week-{wk} lock)", "",
          "Season value, latest-week availability and recent form are separate columns: a player can be "
          "valuable and unavailable.", "",
          "| Pos | Player | value over a league starter | ppg | games | week " + str(wk) + " | last 3 ppg |",
          "|---|---|---|---|---|---|---|"]
    for x in features.liability_wire(recs, score, cfg["season"], wk, rostered, starter_mean):
        L.append(f"| {x['pos']} | {x['name']} ({x['team']}) | {sgn(x['par'])} | {sgn(x['ppg'])} | {x['games']} | "
                 f"{x['latest_week']} | {sgn(x['recent_ppg']) if x['recent_ppg'] is not None else 'n/a'} |")
    mc = features.mirror_categories(recs, score, cfg["season"])
    L += ["", "## Normal Fantasy Mirror", "", "Sabotage stars (half-PPR top quarter, Worst Ball bottom third):"]
    L += [f"- {x['name']} {x['pos']}: half-PPR #{x['ppr_rank']} -> Worst Ball #{x['wb_rank']} of {x['of']}"
          for x in mc["sabotage_stars"][:8]]
    L += ["", "Worst Ball gems (Worst Ball top third, half-PPR bottom half):"]
    L += [f"- {x['name']} {x['pos']}: Worst Ball #{x['wb_rank']} vs half-PPR #{x['ppr_rank']} of {x['of']}"
          for x in mc["worst_ball_not_ppr"][:8]]
    book = features.record_book(recs, score, rs)
    L += ["", f"## Record book: every eligible NFL game this season, {book['ruleset']} ({book['fingerprint'][:12]})",
          "", "Records are kept per ruleset and never merged across rulesets.", ""]
    L += [f"- {k}: {v['name']} ({v['team']}) week {v['week']}, {sgn(v['score'])}" for k, v in book["records"].items()]
    out = rp.REPORTS_DIR / cid / f"season-features-week-{wk:02d}.md"
    rp.safe_output_path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
