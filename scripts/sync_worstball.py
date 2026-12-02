"""Download changed nflverse files for Worst Ball into data/worstball/cache. Network.

Usage:
    .venv/Scripts/python.exe scripts/sync_worstball.py --season 2026
    .venv/Scripts/python.exe scripts/sync_worstball.py --from-season 2022 --to-season 2026

One GitHub API call per release tag (9 per run), then only assets whose
published timestamp or size changed are downloaded, verified against the
published sha256 and swapped into place. Re-running with nothing new upstream
downloads nothing. Exit 0 ok, 1 a download failed, 2 bad arguments.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.nfl_stats import fetch
from leaguepage.worstball import db

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--season", type=int)
    ap.add_argument("--from-season", type=int)
    ap.add_argument("--to-season", type=int)
    ap.add_argument("--core-only", action="store_true", help="skip FTN charting")
    a = ap.parse_args()
    if a.season:
        seasons = [a.season]
    elif a.from_season and a.to_season and a.from_season <= a.to_season:
        seasons = list(range(a.from_season, a.to_season + 1))
    else:
        ap.print_usage()
        return 2
    try:
        with db.run_lock():
            report = fetch.sync_seasons(seasons, charted=not a.core_only)
    except db.AlreadyRunning as e:
        print(f"not started: {e}")
        return 1
    except Exception as e:   # network, digest or size failure: the old file stays in place
        print(f"sync failed: {type(e).__name__}: {e}")
        return 1
    print(f"changed {len(report['changed'])}, unchanged {len(report['unchanged'])}, "
          f"missing upstream {len(report['missing_remote'])}")
    for k in report["changed"]:
        print(f"  updated {k}")
    for k in report["missing_remote"]:
        print(f"  MISSING upstream {k}")
    return 1 if report["missing_remote"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
