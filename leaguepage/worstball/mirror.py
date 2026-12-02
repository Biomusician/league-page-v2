"""The Normal Fantasy Mirror: the same verified performance under conventional half-PPR.

Reference ruleset: config/worstball/half_ppr_reference.json (Sleeper default
half-PPR = The Surfeit's own scoring settings). Computed from the same stat
line Worst Ball scores, with kneel-downs added back because conventional
scoring counts them. Made-FG distances come from the nflverse made buckets.

This is a comparison only. Conventional points never decide a Worst Ball
result, and a historical leaderboard here is not ADP.
"""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from leaguepage.worstball import stats as st

REFERENCE_PATH = Path(__file__).resolve().parents[2] / "config" / "worstball" / "half_ppr_reference.json"
ZERO = Decimal(0)


def load_reference(path: Path = REFERENCE_PATH) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _v(line, stat):
    v, s = st.stat_value(line, stat)
    return v if s == st.OK and v else 0


def half_ppr(line: st.StatLine, ref: dict, *, kneels: tuple = (0, 0), fg_made_buckets: dict | None = None) -> Decimal:
    if line.entity_type == st.DST:
        d = ref["dst"]
        pts = sum((Decimal(d[k]) * _v(line, k) for k in ("def_sacks", "def_interceptions", "def_fumble_recoveries",
                                                         "def_tds", "st_tds", "def_safeties", "def_blocked_kicks")),
                  ZERO)
        allowed = _v(line, "points_allowed")
        for ceiling, value in d["points_allowed_tiers"]:
            if allowed <= ceiling:
                return pts + Decimal(value)
        return pts
    p = {k: Decimal(v) for k, v in ref["player"].items()}
    pts = ZERO
    for stat in ("pass_yards", "pass_tds", "pass_interceptions", "two_pt_conversions", "rush_tds", "receptions",
                 "rec_yards", "rec_tds", "fumbles_lost", "return_tds", "xp_made", "xp_missed"):
        pts += p[stat] * _v(line, stat)
    pts += p["rush_yards"] * (_v(line, "rush_yards") + kneels[1])
    missed = sum(_v(line, s) for s in ("fg_missed_0_29", "fg_missed_30_39", "fg_missed_40_49", "fg_missed_50_59",
                                       "fg_missed_60_plus"))
    pts += p["fg_missed"] * missed
    if fg_made_buckets:
        for bucket, n in fg_made_buckets.items():
            pts += p[bucket] * n
    else:
        pts += p["fg_made_0_39"] * _v(line, "fg_made")
    return pts


def made_buckets_from_row(row: dict | None) -> dict | None:
    if not row:
        return None

    def n(f):
        v = row.get(f, "0")
        return int(float(v)) if v not in ("", "NA") else 0
    return {"fg_made_0_39": n("fg_made_0_19") + n("fg_made_20_29") + n("fg_made_30_39"),
            "fg_made_40_49": n("fg_made_40_49"), "fg_made_50_59": n("fg_made_50_59"),
            "fg_made_60_plus": n("fg_made_60_")}
