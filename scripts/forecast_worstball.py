"""Record a genuine pre-week Worst Ball forecast, or score an earlier one. No network.

Usage:
    .venv/Scripts/python.exe scripts/forecast_worstball.py --season 2026 --week 13 --ruleset candidates/balanced_v0.4_candidate
    .venv/Scripts/python.exe scripts/forecast_worstball.py --evaluate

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
from leaguepage.worstball import calibration as cb
from leaguepage.worstball import db
from leaguepage.worstball import forecast as fc
from leaguepage.worstball import rules

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int)
    ap.add_argument("--week", type=int)
    ap.add_argument("--ruleset", action="append")
    ap.add_argument("--evaluate", action="store_true")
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
    for name in a.ruleset:
        rs = rules.load_ruleset(name)
        recs = cb.load_population([a.season], rs, "CHARTED")
        recs = [r for r in recs if r.week < a.week]          # belt and braces: nothing from the target week
        rows = fc.forecast_week(recs, cb.coefs(rs), a.season, a.week)
        out = fc.record_batch(con, rows, season=a.season, week=a.week, ruleset=rs, kickoff_by_team=kick,
                              revisions=revisions)
        print(f"{rs.key}: batch {out['batch_id']}, {out['forecasts']} forecasts, {out['skipped']} skipped")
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
