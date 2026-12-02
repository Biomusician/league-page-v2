"""Write a scored Worst Ball week's reports to data/worstball/reports/. No network, never posts.

Usage:
    .venv/Scripts/python.exe scripts/report_worstball.py --league shadow_surfeit_2026 --week 12
    .venv/Scripts/python.exe scripts/report_worstball.py --league shadow_surfeit_2026 --week 12 --print

Writes league_chat.txt (short, split into messages on section boundaries),
league_chat.md (extended), team_<slug>.txt/.md, score_breakdown.json,
standings.txt, awards.txt and corrections.txt when the week was rescored.
Every team report is checked to reconcile to the stored score before it is
written. Exit 0 ok, 1 not scored / failed reconciliation, 2 bad arguments.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.worstball import db
from leaguepage.worstball import pipeline as pl
from leaguepage.worstball import reports as rp

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def report(config: dict, week: int, show: bool = False) -> int:
    con = db.connect()
    try:
        view = rp.week_view(con, config, week)
    except LookupError as e:
        print(str(e))
        return 1
    except rp.ReconciliationError as e:
        print(f"refusing to write reports: {e}")
        return 1
    out = rp.write_week(view, max_chars=config.get("report", {}).get("max_message_chars", 1000),
                         config=config)
    print(f"week {week} ({view['status']}) reports in {out}")
    if show:
        print((out / "league_chat.txt").read_text(encoding="utf-8"))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--league", required=True)
    ap.add_argument("--week", type=int, required=True)
    ap.add_argument("--print", action="store_true", dest="show")
    a = ap.parse_args()
    try:
        config = pl.load_config(a.league)
    except (ValueError, FileNotFoundError) as e:
        print(f"bad arguments: {e}")
        return 2
    return report(config, a.week, a.show)


if __name__ == "__main__":
    raise SystemExit(main())
