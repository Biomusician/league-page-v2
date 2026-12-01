"""Sync both leagues from Sleeper and print a status summary.

Usage: .venv/Scripts/python.exe scripts/sync.py [--weeks-back N] [--history-only]

A normal sync fetches every week of the current season not yet final on
disk, then any past season not yet stored. --history-only does the second
part alone: it touches no current-season data and moves no week the Desk
reads, so it can run in the middle of an issue.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.ingest import HistoryResult, sync_all, sync_history_all
from leaguepage.storage import Storage


def _print_history(h: HistoryResult | None) -> None:
    if h is None:
        return
    seasons = sorted(h.fetched + h.stored)
    span = f"{seasons[0]}-{seasons[-1]}" if seasons else "none"
    print(f"       history: past seasons on disk {span}; fetched now: "
          f"{', '.join(sorted(h.fetched)) or 'none'}")
    for w in h.warnings:
        print(f"       history warning: {w}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--weeks-back", type=int, default=1,
                        help="refetch at least this many recent weeks (weeks not yet "
                             "final on disk are always fetched)")
    parser.add_argument("--history-only", action="store_true",
                        help="fetch past seasons only; leave the current season alone")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if args.history_only:
        with Storage() as storage:
            histories = sync_history_all(storage)
        for h in histories:
            print(f"[{'OK ' if not h.warnings else 'WARN'}] {h.league.slug:8s}")
            _print_history(h)
        return 1 if any(h.warnings for h in histories) else 0

    with Storage() as storage:
        results = sync_all(storage, weeks_back=args.weeks_back)
        # The Desk reads this to say how old its data is. Only the Desk's
        # own sync job used to write it, so a sync run from here left the
        # Issue Room reporting "synced 12 days ago" on data an hour old,
        # and a stale-data warning built on it would have been wrong in
        # the direction that matters.
        from leaguepage.sync_jobs import LAST_SYNC_KEY, _now, record_league_context
        storage.set_meta(LAST_SYNC_KEY, _now())
        week = storage.get_meta("current_week")
        season_type = storage.get_meta("season_type")

        # Everything a sync records after the fetch -- analytical snapshots
        # (so "X changed since last week" is historical fact), the Change
        # Inbox baseline, per-move positional context, the takes -- through
        # the one function the Desk's sync job runs. This script used to
        # carry its own copy of half of it and left the inbox a week stale.
        for r in results:
            if not r.ok:
                continue
            # One league's recording failing must not skip the other or
            # swallow the summary below; it is reported as that league's
            # failure instead.
            try:
                for line in record_league_context(storage, r.league, int(week or 1)):
                    print(f"       {line}")
            except Exception as exc:  # noqa: BLE001 -- reported, then counted as a failure
                r.ok = False
                r.error = f"recording context failed: {exc!r}"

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
        _print_history(r.history)
        if r.error:
            print(f"       error: {r.error}")
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
