"""Validate an OFFICIAL Worst Ball config and, only if it is complete, register it. No network.

Usage:
    .venv/Scripts/python.exe scripts/init_worstball_competition.py --config config/worstball/official_sample.json --check
    .venv/Scripts/python.exe scripts/init_worstball_competition.py --config <file> --init

--check lists every problem and changes nothing. --init registers the
competition in data/worstball/worstball.sqlite3 (insert-only; a second run
with the same config is a no-op, a changed config is refused). It never
creates a Sleeper league and never contacts Sleeper.
Exit 0 ok, 1 invalid config, 2 bad arguments.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.worstball import competition as comp
from leaguepage.worstball import db
from leaguepage.worstball import official
from leaguepage.worstball import pipeline as pl
from leaguepage.worstball import rules

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--init", action="store_true")
    a = ap.parse_args()
    cfg = pl.load_config(a.config)
    errs = official.validate(cfg)
    if errs:
        print(f"{a.config}: NOT READY ({len(errs)} problem(s))")
        for e in errs:
            print(f"  - {e}")
        return 1
    print(f"{a.config}: valid official config for {cfg['competition_id']}")
    if a.init:
        con = db.connect()
        comp.ensure_competition(con, cfg, rules.load_ruleset(cfg["ruleset"]))
        print(f"registered {cfg['competition_id']} (insert-only; re-running is a no-op)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
