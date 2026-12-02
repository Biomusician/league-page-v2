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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.nfl_stats import normalize as nz
from leaguepage.nfl_stats import sources as src
from leaguepage.worstball import calibration as cb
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


def evaluate_all(con) -> int:
    batches = con.execute("SELECT * FROM forecast_batches ORDER BY batch_id").fetchall()
    for b in batches:
        sd = nz.load_season(b["season"], charted=True)
        done = len(nz.completed_games(sd, b["week"])) == len(nz.scheduled_games(sd, b["week"]))
        if not done:
            print(f"batch {b['batch_id']} week {b['week']}: games not all final yet")
            continue
        rs = next((rules.load_ruleset(p) for p in _ruleset_paths() if rules.load_ruleset(p).fingerprint
                   == b["ruleset_fingerprint"]), None)
        if rs is None:
            print(f"batch {b['batch_id']}: ruleset {b['ruleset_fingerprint'][:12]} not found; cannot score")
            continue
        recs = [r for r in cb.load_population([b["season"]], rs, "CHARTED") if r.week == b["week"]]
        fc.record_outcomes(con, b["batch_id"], recs, cb.coefs(rs))
        print(f"batch {b['batch_id']} {b['method']} {b['ruleset_key']} week {b['week']}: "
              f"{json.dumps(fc.evaluate(con, b['batch_id']), default=lambda x: round(x, 3))}")
    return 0


def _ruleset_paths():
    yield from sorted(rules.RULES_DIR.glob("*.json"))
    yield from sorted((rules.RULES_DIR / "candidates").glob("*.json"))


if __name__ == "__main__":
    raise SystemExit(main())
