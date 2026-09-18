"""Sync both leagues from Sleeper and print a status summary.

Usage: .venv/Scripts/python.exe scripts/sync.py [--weeks-back N]
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.ingest import sync_all
from leaguepage.storage import Storage


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--weeks-back", type=int, default=1)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    with Storage() as storage:
        results = sync_all(storage, weeks_back=args.weeks_back)
        # The Desk reads this to say how old its data is. Only the Desk's
        # own sync job used to write it, so a sync run from here left the
        # Issue Room reporting "synced 12 days ago" on data an hour old,
        # and a stale-data warning built on it would have been wrong in
        # the direction that matters.
        from leaguepage.sync_jobs import LAST_SYNC_KEY, _now
        storage.set_meta(LAST_SYNC_KEY, _now())
        week = storage.get_meta("current_week")
        season_type = storage.get_meta("season_type")

        # persist weekly analytical snapshots so later "X changed since last
        # week" claims are historical fact, not retroactive recomputation
        from leaguepage.matchup_analysis import weekly_scores
        from leaguepage.team_analytics import get_snapshot, record_snapshot

        for r in results:
            if not r.ok:
                continue
            data = storage.get_league(r.league.league_id) or {}
            season = str(data.get("season") or "")
            if not season:
                continue
            if not get_snapshot(storage, r.league, season, 0):
                record_snapshot(storage, r.league, season, 0)
            scores = weekly_scores(storage, r.league.league_id, int(week or 1))
            played = max((len(v) for v in scores.values()), default=0)
            if played:
                record_snapshot(storage, r.league, season, played)

            # persist per-transaction before/after positional context while
            # values are still current; render never reconstructs it later
            from leaguepage.transaction_analysis import record_transaction_contexts

            stored = record_transaction_contexts(storage, r.league)
            if stored:
                print(f"       stored positional context for {stored} "
                      f"transaction(s) in {r.league.slug}")

    print(f"\nFantasy week: {week} (NFL season_type: {season_type})")
    ok = True
    for r in results:
        status = "OK " if r.ok else "FAIL"
        print(
            f"[{status}] {r.league.slug:8s} rosters={r.rosters} users={r.users} "
            f"drafts={r.drafts} picks={r.picks} weeks={r.weeks_synced}"
        )
        for w in r.warnings:
            print(f"       warning: {w}")
        if r.error:
            print(f"       error: {r.error}")
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
