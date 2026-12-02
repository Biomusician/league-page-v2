"""Score a Worst Ball week from the local cache and League Page's Sleeper data. No network.

Usage:
    .venv/Scripts/python.exe scripts/score_worstball.py --league shadow_surfeit_2026 --week 12
    .venv/Scripts/python.exe scripts/score_worstball.py --league shadow_surfeit_2026 --weeks 1-12

--league names a config in config/worstball/ (or a path). Locks rosters if the
week has no lock yet, scores every rostered player, picks lineups, decides
results, sets the week's status and stores a new score run only if anything
changed (an identical rerun writes nothing). Exit 0 when every week scored
(any status), 1 on an error, 2 on bad arguments.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.nfl_stats import normalize as nz
from leaguepage.worstball import db
from leaguepage.worstball import eligibility as el
from leaguepage.worstball import pipeline as pl

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def parse_weeks(a) -> list[int]:
    if a.week:
        return [a.week]
    lo, _, hi = a.weeks.partition("-")
    return list(range(int(lo), int(hi or lo) + 1))


def score(config: dict, weeks: list[int]) -> int:
    sd = nz.load_season(config["season"], charted=config["profile"] != "CORE")
    pidx = el.load_participation(config["season"])
    failed = 0
    for w in weeks:
        try:
            r = pl.run_week(config, w, season_data=sd, participation=pidx)
        except Exception as e:
            print(f"week {w}: ERROR {type(e).__name__}: {e}")
            failed += 1
            continue
        what = "new run" if r.created else "unchanged"
        print(f"week {w}: {r.status} ({what}{', run ' + str(r.run_id) if r.run_id else ''}; locks {r.lock_method})")
        for reason in r.reasons[:8]:
            print(f"    - {reason}")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--league", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--week", type=int)
    g.add_argument("--weeks")
    a = ap.parse_args()
    try:
        config = pl.load_config(a.league)
        weeks = parse_weeks(a)
    except (ValueError, FileNotFoundError) as e:
        print(f"bad arguments: {e}")
        return 2
    try:
        with db.run_lock():
            return score(config, weeks)
    except db.AlreadyRunning as e:
        print(f"not started: {e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
