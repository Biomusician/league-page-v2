"""Fit the head-to-head model's season constants and write them to refdata.

Usage: .venv/Scripts/python.exe scripts/derive_h2h_constants.py [--week N]

Writes refdata/h2h/constants_<season>.json: one beta per league (points per
unit of preseason lineup value, fitted on this season's skill-position
starter-weeks), sigma2 and tau2 pooled across both leagues, and each
league's level, with the weeks they came from and when. The file is
git-tracked so a number the Commissioner saw can be recomputed from the
constants it was computed with. Re-run after each completed week; the
weights then move with the evidence rather than with anyone's opinion.

The model's stage is private (leaguepage.h2h_model.STAGE): this script
changes what the Commissioner's forecast ledger computes with, and nothing
a reader or an authoring packet sees.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage import h2h_inputs  # noqa: E402
from leaguepage.config import LEAGUES  # noqa: E402
from leaguepage.storage import Storage  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--week", type=int, default=None,
                        help="the week being previewed (default: current_week)")
    args = parser.parse_args()
    with Storage() as storage:
        week = args.week or int(storage.get_meta("current_week") or 1)
        doc = h2h_inputs.derive_season_constants(storage, list(LEAGUES), week)
        if not doc:
            print("not enough completed weeks to fit anything; nothing written")
            return 1
        path = h2h_inputs.constants_path(doc["season"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
        print(f"wrote {path.relative_to(path.parents[2])}")
        for slug, c in doc["constants"].items():
            fit = doc["fits"][slug]
            print(f"  {slug:8s} beta={c['beta']:.4f} (se {fit['se']:.4f}, n={fit['n']}, "
                  f"r2={fit['r2']:.3f}) level={c['league_mean']:.1f}")
        pooled = doc["pooled"]
        print(f"  pooled   sigma2={pooled['sigma2']:.1f} (df {pooled['df_sigma']}) "
              f"tau2={pooled['tau2'] if pooled['tau2'] is None else round(pooled['tau2'], 1)} "
              f"(df {pooled['df_tau']})")
        for league in LEAGUES:
            odds = h2h_inputs.week_odds(storage, league, week, constants=doc["constants"].get(league.slug))
            print(f"\n{league.slug} week {week}: {len(odds)} games")
            for key, res in odds.items():
                if res["status"] == "ok":
                    a, b = res["display"]
                    print(f"  {key:12s} {a:2d}:{b:<2d} {res['word']:9s} "
                          f"exp {res['sides']['a']['expected']:.1f} v {res['sides']['b']['expected']:.1f}")
                else:
                    print(f"  {key:12s} abstain: {res['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
