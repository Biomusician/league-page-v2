"""The frozen evaluation framework, executable (config/worstball/evaluation/).

The framework file states what is judged; this module is the one way it is
computed, so two people running it on the same data get the same PASS,
FAIL or INCONCLUSIVE. Everything that could vary is a constant here and is
pinned (by git blob) in the framework file.

Gating checks (independent of the ruleset's design):
  C1 vor_parity    every position's VOR share 0.5-2.0x its half-PPR share
  C2 spread        team-week SD 0.7-1.1x half-PPR (streaming simulations)
  C3 weights       QB share of team-week variance <= 0.30; K + DST <= 0.30
  C4 volume_strict top-24 RB/WR/TE scorers who are usage-pool players >= 0.80
  C5 V5            non-pool appearances beating the week's pool median
                   <= 0.60 (QB 0.75)
  C6 I1            each week's top-10 half-PPR lines scoring below the week's
                   pool median >= 0.80 at QB, RB, WR and TE
  C7 V8            part-timers among the top player-seasons by points per
                   appearance <= 0.25 (QB 0.10)
Design targets (reported, never evidence): T1 = V4 break-even within 10% of
the median; T2 = sign of the V1 slope (> 0) and the V2 slope (< 0).

Intervals. C1, C4-C7: a week-block bootstrap. One block is one (season,
week); BOOT_N resamples of the evaluated weeks with replacement, seeded with
BOOT_SEED; the interval is the 10th-90th percentile of the statistic. C2/C3:
SIM_LEAGUES simulated 12-team leagues, each drafting distinct rosters
(BOARD_NOISE), streaming, points_first lineups and vacancy policy G as the
official config uses; the interval is a bootstrap of the league mean (same
N and seed). A per-position check passes only if every position passes.

Verdict for an interval [lo, hi] against an acceptance region: PASS if the
whole interval is inside, FAIL if the whole interval is outside, otherwise
INCONCLUSIVE.
"""
from __future__ import annotations

import dataclasses
import random
import statistics

from leaguepage.worstball import backtest as bt
from leaguepage.worstball import calibration as cb
from leaguepage.worstball import volume_criteria as vcr

BOOT_N = 1000
BOOT_SEED = 20261202
INTERVAL = (0.10, 0.90)
SIM_LEAGUES = 24
BOARD_NOISE = 2.0
SIM_OBJECTIVE = "points_first"
SIM_VACANCY = {"policy": "G", "margin": "2.00", "fallback": "-60.00"}
SKILL = ("QB", "RB", "WR", "TE")

PASS, FAIL, INCONCLUSIVE = "PASS", "FAIL", "INCONCLUSIVE"


def verdict(lo: float, hi: float, low: float = float("-inf"), high: float = float("inf")) -> str:
    """Acceptance region [low, high]."""
    if lo != lo or hi != hi:
        return INCONCLUSIVE
    if low <= lo and hi <= high:
        return PASS
    if hi < low or lo > high:
        return FAIL
    return INCONCLUSIVE


def combine(verdicts) -> str:
    v = list(verdicts)
    if v and all(x == PASS for x in v):
        return PASS
    if any(x == FAIL for x in v):
        return FAIL
    return INCONCLUSIVE


def interval(values: list[float]) -> tuple[float, float]:
    xs = sorted(x for x in values if x == x)
    if not xs:
        return float("nan"), float("nan")
    return cb._pct(xs, INTERVAL[0]), cb._pct(xs, INTERVAL[1])


def blocks(recs, weeks: set) -> dict:
    out: dict = {}
    for r in recs:
        if (r.season, r.week) in weeks:
            out.setdefault((r.season, r.week), []).append(r)
    return out


def resample(by_week: dict, rng: random.Random) -> list:
    """One week-block bootstrap sample. A week drawn twice is kept as two weeks
    (relabelled week 1000+i, same season), so pools and medians stay per week."""
    keys = sorted(by_week)
    out = []
    for i in range(len(keys)):
        k = keys[rng.randrange(len(keys))]
        out += [dataclasses.replace(r, week=1000 + i) for r in by_week[k]]
    return out


def weekly_stats(recs, coefs: dict, cuts: dict) -> dict:
    """Every week-level statistic of one sample (C1, C4, C5, C6, C7, T1, T2)."""
    score = lambda r: cb.fast_score(r, coefs)   # noqa: E731
    seasons = sorted({r.season for r in recs})
    pb = cb.pools(recs)
    wb = cb.positional_balance(pb, score)
    hp = cb.positional_balance(pb, lambda r: r.half_ppr)
    out = {"C1": {p: (wb[p]["vor_share"] / hp[p]["vor_share"]) if hp[p]["vor_share"] > 0 else float("inf")
                  for p in cb.POSITIONS},
           "C4": bt.top_scorer_volume_share(recs, score, seasons)}
    m = vcr.evaluate(vcr.prepare(recs, cuts=cuts), coefs, seasons)
    for key, field in (("C5", "V5"), ("C6", "I1"), ("C7", "V8"), ("T1", "V4_dev"), ("T2a", "V1_slope"),
                       ("T2b", "V2_slope")):
        out[key] = {p: m[p][field] for p in SKILL if p in m}
    return out


def _thresholds(key: str, pos: str) -> tuple[float, float]:
    skill = pos != "QB"
    return {"C1": (0.5, 2.0), "C4": (0.80, float("inf")),
            "C5": (float("-inf"), 0.60 if skill else 0.75), "C6": (0.80, float("inf")),
            "C7": (float("-inf"), 0.25 if skill else 0.10)}[key]


def weekly_checks(recs, coefs: dict, weeks: set, cuts: dict, n: int = BOOT_N, seed: int = BOOT_SEED) -> dict:
    """recs: population records (they must include `weeks`); cuts: from
    vcr.prepare(<2022-24 records>)["cuts"]. Returns per check: point
    estimate, interval and verdict, per position where it applies."""
    by_week = blocks(recs, weeks)
    if not by_week:
        raise ValueError("no records in the evaluated weeks")
    point = weekly_stats([r for rows in by_week.values() for r in rows], coefs, cuts)
    rng = random.Random(seed)
    draws = [weekly_stats(resample(by_week, rng), coefs, cuts) for _ in range(n)]
    out = {"weeks": sorted(by_week), "bootstrap": {"n": n, "seed": seed, "interval": INTERVAL}}
    for key in ("C1", "C4", "C5", "C6", "C7"):
        if key == "C4":
            lo, hi = interval([d["C4"] for d in draws])
            out[key] = {"value": point["C4"], "interval": (lo, hi), "verdict": verdict(lo, hi, *_thresholds(key, ""))}
            continue
        per = {}
        for pos in point[key]:
            lo, hi = interval([d[key].get(pos, float("nan")) for d in draws])
            per[pos] = {"value": point[key][pos], "interval": (lo, hi),
                        "verdict": verdict(lo, hi, *_thresholds(key, pos))}
        out[key] = {"positions": per, "verdict": combine(x["verdict"] for x in per.values())}
    out["design_targets"] = {
        "T1": {p: {"value": point["T1"][p], "met": abs(point["T1"][p]) <= 0.10} for p in point["T1"]},
        "T2": {p: {"V1_slope": point["T2a"][p], "V2_slope": point["T2b"][p],
                   "met": point["T2a"][p] > 0 and point["T2b"][p] < 0} for p in point["T2a"]},
    }
    return out


def sim_checks(recs, coefs: dict, season: int, leagues: int = SIM_LEAGUES, n: int = BOOT_N,
               seed: int = BOOT_SEED) -> dict:
    """C2 and C3 for one season (records must include the prior season, which
    the draft board reads)."""
    score = lambda r: cb.fast_score(r, coefs)   # noqa: E731
    per = []
    for lg in range(leagues):
        kw = dict(leagues=1, seed=lg + 1, streaming=True, objective=SIM_OBJECTIVE, vacancy_policy=SIM_VACANCY,
                  board_noise=BOARD_NOISE)
        wb = cb.simulate_season(recs, season, score, **kw)
        hp = cb.simulate_season(recs, season, lambda r: r.half_ppr, **kw)
        vs = bt.variance_shares(wb)
        per.append({"C2": wb["team_week_sd"] / hp["team_week_sd"], "qb": vs["QB"], "kdst": vs["K"] + vs["DEF"]})
    rng = random.Random(seed)
    out = {"season": season, "leagues": leagues, "board_noise": BOARD_NOISE}
    for key, (low, high) in (("C2", (0.7, 1.1)), ("qb", (float("-inf"), 0.30)), ("kdst", (float("-inf"), 0.30))):
        vals = [p[key] for p in per]
        means = [statistics.fmean(rng.choice(vals) for _ in vals) for _ in range(n)]
        lo, hi = interval(means)
        out[key] = {"value": statistics.fmean(vals), "interval": (lo, hi), "verdict": verdict(lo, hi, low, high)}
    out["C3"] = {"verdict": combine([out["qb"]["verdict"], out["kdst"]["verdict"]])}
    return out
