"""Backtest a Worst Ball ruleset against conventional half-PPR, season by season. No network.

Usage:
    .venv/Scripts/python.exe scripts/backtest_worstball.py --from-season 2022 --to-season 2026
    .venv/Scripts/python.exe scripts/backtest_worstball.py --from-season 2023 --to-season 2025 --ruleset candidates/volume_v0.1

Scores every regular-season player-game and DST game with the engine and
reports, per season: positional top-12/24 means, replacement level, VOR
shares against half-PPR, negative-score frequency, FLEX composition,
correlation with half-PPR, category variance shares, simulated-league team
spread and margins (drafts use the previous season only), and the pass
bands. Writes data/worstball/backtests/backtest-<ruleset>/results.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.nfl_stats.sources import WB_DATA_DIR
from leaguepage.worstball import backtest as bt
from leaguepage.worstball import calibration as cb
from leaguepage.worstball import rules

sys.path.insert(0, str(Path(__file__).resolve().parent))
from calibrate_worstball import clean, f2, pct  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from-season", type=int, required=True)
    ap.add_argument("--to-season", type=int, required=True)
    ap.add_argument("--ruleset", default="balanced_v0.2")
    ap.add_argument("--leagues", type=int, default=6)
    a = ap.parse_args()
    if a.from_season > a.to_season or a.from_season < 2022:
        print("seasons must be 2022 or later, from <= to")
        return 2
    path = Path(a.ruleset)
    rs = rules.load_ruleset(path if path.suffix == ".json" else
                            (rules.RULES_DIR / f"{a.ruleset}.json"))
    seasons = list(range(a.from_season, a.to_season + 1))
    recs = cb.load_population(seasons, rs)
    if cb.verify_fast_path(recs, rs):
        print("fast path disagrees with the engine")
        return 1
    res = {}
    cache: dict = {}
    for s in seasons:
        ev = bt.evaluate(recs, rs, [s], leagues=a.leagues, simulate=s > a.from_season, half_ppr_cache=cache)
        res[s] = ev
        print(f"== {s} ({rs.key}) bands passed {ev['bands']['passed']}")
        for p in cb.POSITIONS:
            b, h = ev["balance"][p], ev["half_ppr"]["balance"][p]
            print(f"  {p:3} top12 {f2(b['top12_mean']):>7} repl {f2(b['replacement_mean']):>7} "
                  f"VOR {pct(b['vor_share']):>4} (half-PPR {pct(h['vor_share']):>4}) "
                  f"neg starters {pct(b['negative_share_starters']):>4} corr {f2(ev['corr_half_ppr'][p])}")
        if ev.get("sim"):
            print(f"  team-week SD {f2(ev['sim']['team_week_sd'])} vs half-PPR {f2(ev['half_ppr']['sim']['team_week_sd'])}")
    out = WB_DATA_DIR / "backtests" / f"backtest-{rs.key}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(clean({str(k): v for k, v in res.items()}), indent=1),
                                      encoding="utf-8")
    print(f"wrote {out / 'results.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
