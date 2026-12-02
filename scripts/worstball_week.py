"""The one weekly Worst Ball command: SYNC -> VALIDATE -> SCORE -> REPORT.

Usage:
    .venv/Scripts/python.exe scripts/worstball_week.py --league shadow_surfeit_2026 --week 12
    .venv/Scripts/python.exe scripts/worstball_week.py --league shadow_surfeit_2026 --week 12 --no-sync

SYNC downloads changed nflverse files (network; skip with --no-sync).
League Page's own Sleeper data is NOT synced here: run scripts/sync.py first
(the Task Scheduler proposal in docs/worstball/OPERATIONS.md does both).
VALIDATE is the week-status check inside scoring (game coverage, source rows,
identities, participation, charting, locks, settlement window); its reasons
are printed. SCORE stores a new run only if something changed. REPORT writes
the copy-ready files. Nothing is posted.

Writes data/worstball/last_run.json. Exit codes: 0 done, 1 a step failed,
2 bad arguments, 3 another Worst Ball job is running.
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.nfl_stats import fetch
from leaguepage.nfl_stats import normalize as nz
from leaguepage.nfl_stats.sources import WB_DATA_DIR
from leaguepage.worstball import db
from leaguepage.worstball import eligibility as el
from leaguepage.worstball import pipeline as pl
from leaguepage.worstball import reports as rp

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--league", required=True)
    ap.add_argument("--week", type=int, required=True)
    ap.add_argument("--no-sync", action="store_true")
    a = ap.parse_args()
    try:
        config = pl.load_config(a.league)
    except (ValueError, FileNotFoundError) as e:
        print(f"bad arguments: {e}")
        return 2
    status = {"started": datetime.now(timezone.utc).isoformat(timespec="seconds"), "league": a.league,
              "week": a.week, "steps": {}}
    code = 0
    try:
        with db.run_lock():
            step = "sync"
            if not a.no_sync:
                rep = fetch.sync_seasons([config["season"]], charted=config["profile"] != "CORE")
                status["steps"]["sync"] = {"changed": rep["changed"], "missing": rep["missing_remote"]}
                print(f"SYNC: {len(rep['changed'])} changed, {len(rep['missing_remote'])} missing upstream")
            else:
                status["steps"]["sync"] = "skipped"
            step = "score"
            sd = nz.load_season(config["season"], charted=config["profile"] != "CORE")
            pidx = el.load_participation(config["season"])
            run = pl.run_week(config, a.week, season_data=sd, participation=pidx)
            print(f"VALIDATE: {run.status}")
            for r in run.reasons[:10]:
                print(f"    - {r}")
            print(f"SCORE: {'new run ' + str(run.run_id) if run.created else 'unchanged'}")
            status["steps"]["score"] = {"status": run.status, "reasons": run.reasons, "run_id": run.run_id,
                                        "created": run.created}
            step = "report"
            if run.run_id is not None:
                con = db.connect()
                view = rp.week_view(con, config, a.week)
                out = rp.write_week(view, max_chars=config.get("report", {}).get("max_message_chars", 1000),
                         config=config)
                print(f"REPORT: {out}")
                status["steps"]["report"] = str(out)
            else:
                print("REPORT: skipped (week not scored)")
                code = 1
    except db.AlreadyRunning as e:
        print(f"not started: {e}")
        return 3
    except Exception as e:
        print(f"FAILED during {step}: {type(e).__name__}: {e}")
        status["error"] = {"step": step, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()}
        code = 1
    status["finished"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    status["exit_code"] = code
    WB_DATA_DIR.mkdir(parents=True, exist_ok=True)
    (WB_DATA_DIR / "last_run.json").write_text(json.dumps(status, indent=1, default=str), encoding="utf-8")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
