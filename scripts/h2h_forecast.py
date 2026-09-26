"""Record this week's head-to-head forecasts in the private ledger and score
the ones whose week has finished.

Usage: .venv/Scripts/python.exe scripts/h2h_forecast.py [--week N]

Run it before kickoff (Tuesday to Saturday) to record the week's forecasts,
and again after the week completes to score them. The ledger lives at
data/h2h/forecasts_<season>.json, gitignored, and is the model's only
surface: nothing public reads it, the authoring packets do not carry it,
and the Common Tactical Picture header stays empty until this ledger says
the model beats a coin flip out of sample (docs/DECISIONS.md).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage import h2h_inputs  # noqa: E402
from leaguepage.config import DATA_DIR, LEAGUES  # noqa: E402
from leaguepage.storage import Storage  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--week", type=int, default=None)
    args = parser.parse_args()
    with Storage() as storage:
        week = args.week or int(storage.get_meta("current_week") or 1)
        season = None
        for league in LEAGUES:
            season = season or str((storage.get_league(league.league_id) or {}).get("season") or "")
        if not season:
            print("no synced season")
            return 1
        path = DATA_DIR / "h2h" / f"forecasts_{season}.json"
        ledger = h2h_inputs.forecast_ledger_update(storage, list(LEAGUES), week, path)
    forecasts = ledger["forecasts"]
    this_week = [f for f in forecasts.values() if f["week"] == week]
    print(f"ledger: {path.relative_to(path.parents[2])}")
    print(f"week {week}: {len(this_week)} forecast(s) on file")
    for f in sorted(this_week, key=lambda x: (x["league"], x["key"])):
        a, b = f["display"]
        scope = " (head-to-head only)" if f["median_league"] else ""
        print(f"  {f['league']:8s} {f['key']:12s} {a:2d}:{b:<2d}{scope}")
    s = ledger["summary"]
    if s.get("scored"):
        print(f"scored {s['scored']} game(s): Brier {s['brier']} against a coin flip's "
              f"{s['coin_flip_brier']}; by favourite share: "
              + ", ".join(f"{band} {row['favourite_won']}/{row['games']}"
                          for band, row in sorted(s["by_band"].items())))
    else:
        print(f"nothing scored yet ({s.get('pending', 0)} pending)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
