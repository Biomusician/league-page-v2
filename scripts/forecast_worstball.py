"""Record a genuine pre-week Worst Ball forecast, or score an earlier one. No network.

Usage:
    .venv/Scripts/python.exe scripts/forecast_worstball.py --season 2026 --week 13 --ruleset candidates/balanced_v0.4_candidate
    .venv/Scripts/python.exe scripts/forecast_worstball.py --season 2026 --week 13 --ruleset candidates/balanced_v0.4_candidate --method wb-forecast-0.1
    .venv/Scripts/python.exe scripts/forecast_worstball.py --evaluate

--method picks the forecaster (default wb-baseline-1); every batch records it.
wb-forecast-0.1 also reads up to four earlier cached seasons and the weekly
rosters through the previous week.

Recording reads only cached data from weeks before the target week and is
refused at or after the week's first kickoff; players whose game has already
kicked off are skipped. Batches are insert-only in data/worstball/worstball.sqlite3.
--evaluate fills outcomes for every batch whose week is now complete in the
cache and prints the scores (it never edits a forecast).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.nfl_stats import normalize as nz
from leaguepage.nfl_stats import sources as src
from leaguepage.worstball import calibration as cb
from leaguepage.worstball import competition as comp
from leaguepage.worstball import db
from leaguepage.worstball import eligibility as el
from leaguepage.worstball import forecast as fc
from leaguepage.worstball import rules
from leaguepage.worstball import valuation as vl

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int)
    ap.add_argument("--week", type=int)
    ap.add_argument("--ruleset", action="append")
    ap.add_argument("--evaluate", action="store_true")
    ap.add_argument("--method", choices=(fc.METHOD, vl.METHOD), default=fc.METHOD,
                    help=f"default {fc.METHOD}; {vl.METHOD} is experimental (leaguepage/worstball/valuation.py)")
    a = ap.parse_args()
    con = db.connect()
    if a.evaluate:
        return evaluate_all(con)
    if not (a.season and a.week and a.ruleset):
        print("--season, --week and --ruleset are required to record")
        return 2
    schedule = nz.load_schedule()
    kick = fc.kickoffs(schedule, a.season, a.week)
    sd = nz.load_season(a.season, charted=True, schedule=schedule)
    revisions = {k: v["sha256"] for k, v in sd.revisions.items()}
    seasons, status = [a.season], None
    if a.method == vl.METHOD:
        # prior seasons for history and for fitting the availability table and intervals
        seasons = [s for s in range(a.season - vl.HISTORY_SEASONS, a.season + 1)
                   if src.local_path(src.SOURCES["stats_player"], s, src.CACHE_DIR).exists()]
        status = {}
        for s in seasons:
            for (w, gsis), v in el.load_participation(s).roster_status.items():
                if s < a.season or w < a.week:              # the previous week's roster at the latest
                    status[(s, w, gsis)] = v
    for name in a.ruleset:
        rs = rules.load_ruleset(name)
        recs = cb.load_population(seasons, rs, "CHARTED")
        # belt and braces: nothing from the target week or later
        recs = [r for r in recs if r.season < a.season or r.week < a.week]
        if a.method == vl.METHOD:
            rows = vl.forecast_week_v01(recs, cb.coefs(rs), a.season, a.week, status=status,
                                        teams_playing=set(kick))
        else:
            rows = fc.forecast_week(recs, cb.coefs(rs), a.season, a.week)
        out = fc.record_batch(con, rows, season=a.season, week=a.week, ruleset=rs, kickoff_by_team=kick,
                              revisions=revisions, method=a.method, inputs_sha=fc.inputs_fingerprint(recs),
                              params={"seasons_read": seasons},
                              source_times={k: v["updated_at"] for k, v in sd.revisions.items()})
        print(f"{rs.key} {a.method}: batch {out['batch_id']}, {out['forecasts']} forecasts, "
              f"{out['skipped']} skipped, batch sha256 {out['batch_sha256']}")
    return 0


def batch_ruleset(con, b):
    """The batch's ruleset from its stored body. Batches recorded before bodies
    were kept fall back to a ruleset FILE whose fingerprint (a hash of the
    whole body, notes included) still matches; that body is then stored, so
    a later edit of the file cannot orphan the batch."""
    rs = fc.stored_ruleset(con, b["batch_id"])
    if rs is not None:
        return rs
    for p in _ruleset_paths():
        try:
            cand = rules.load_ruleset(p)
        except rules.RulesetError:
            continue                    # not a ruleset file (e.g. half_ppr_reference.json)
        if cand.fingerprint == b["ruleset_fingerprint"]:
            comp.store_ruleset_body(con, cand)
            return cand
    return None


def evaluate_all(con) -> int:
    now = datetime.now(timezone.utc)
    batches = con.execute("SELECT * FROM forecast_batches ORDER BY batch_id").fetchall()
    scored: dict = {}
    for b in batches:
        print(f"batch {b['batch_id']} {b['method']} {b['ruleset_key']} week {b['week']}: "
              f"stored digest {fc.verify_batch(con, b['batch_id'])}")
        rs = batch_ruleset(con, b)
        if rs is None:
            print(f"  ruleset {b['ruleset_fingerprint'][:12]} has no stored body and no matching file; cannot score")
            continue
        recs = cb.load_population([b["season"]], rs, "CHARTED")
        week_recs = [r for r in recs if r.week == b["week"]]
        ids = [r["gsis_id"] for r in con.execute("SELECT gsis_id FROM forecasts WHERE batch_id=?", (b["batch_id"],))]
        if not con.execute("SELECT 1 FROM forecast_outcomes WHERE batch_id=? LIMIT 1", (b["batch_id"],)).fetchone():
            sd = nz.load_season(b["season"], charted=True)
            why = fc.outcome_ready(sd, b["week"], week_recs, ids, now=now)
            if why:
                print("  outcomes NOT recorded (written once, so this waits): " + "; ".join(why))
                continue
            fc.record_outcomes(con, b["batch_id"], week_recs, cb.coefs(rs), now=now)
        coefs = cb.coefs(rs)
        ref = {p: {"mean": (sum(cb.fast_score(r, coefs) for r in v["recs"]) / len(v["recs"])) if v["recs"] else 0.0,
                   "share": v["share"]} for p, v in fc.reference(recs, b["season"], b["week"]).items()}
        res = fc.evaluate(con, b["batch_id"], ref)
        scored[b["batch_id"]] = (b, set(ids), res)
        print("  " + json.dumps(res, default=lambda x: round(x, 4) if isinstance(x, float) else str(x)))
    # the two methods on the players both cover, per (week, ruleset)
    pairs: dict = {}
    for bid, (b, ids, _) in scored.items():
        pairs.setdefault((b["season"], b["week"], b["ruleset_fingerprint"]), []).append(bid)
    for key, bids in sorted(pairs.items()):
        if len(bids) == 2:
            common = scored[bids[0]][1] & scored[bids[1]][1]
            for bid in bids:
                g = fc.evaluate(con, bid, only=common).get("given_appearance", {})
                print(f"common players ({len(common)}) week {key[1]} batch {bid} {scored[bid][0]['method']}: "
                      f"mse {g.get('mse', float('nan')):.3f}, mae {g.get('mae', float('nan')):.3f}")
    # week-clustered summary per (method, ruleset); no skill claim before 4 weeks
    series: dict = {}
    for bid, (b, _, res) in scored.items():
        g = res.get("given_appearance", {})
        series.setdefault((b["method"], b["ruleset_key"]), []).append(g.get("skill_vs_reference", float("nan")))
    for (method, key), vals in sorted(series.items()):
        print(f"{method} {key}: skill vs reference {json.dumps(fc.week_clustered(vals), default=str)}")
    return 0


def _ruleset_paths():
    yield from sorted(rules.RULES_DIR.glob("*.json"))
    yield from sorted((rules.RULES_DIR / "candidates").glob("*.json"))


if __name__ == "__main__":
    raise SystemExit(main())
