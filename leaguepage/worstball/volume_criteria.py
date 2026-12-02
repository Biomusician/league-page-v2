"""'Rewards sustained inefficient volume': eight measured criteria (V1-V8).

Proposed by tranche-2 Specialist A. HONEST STATUS: drafted after the
specialist had seen results on 2022-2025, so they are PROPOSED, not
pre-registered. The Commissioner should freeze or amend them before any
candidate is adopted. Definitions are fixed here so every candidate is
measured the same way:

  efficiency   QB pass yds/attempt; RB (rush+rec yds)/(carries+targets);
               WR/TE yds/target. Medians and terciles come from 2022-2024
               usage-pool lines with a real workload (QB >= 15 opportunities,
               RB >= 8, WR >= 5, TE >= 4) and never move.
  regular      >= 8 appearances in a season, >= 60% of them in the usage pool
  part-timer   <= 25% of appearances in the usage pool

  V1 inefficient volume pays: least-efficient-third slope of score on
     opportunities >= +0.05 (QB > 0) AND high-volume minus low-volume mean >= +1.0
  V2 efficient volume costs: most-efficient-third slope <= -0.05
  V3 below-median-efficiency regulars beat part-timers per scheduled week by
     >= 0.25 and are positive per appearance
  V4 the fitted break-even efficiency is within 10% of the median
  V5 (diagnostic) non-pool appearances beat the week's pool median <= 60% (QB 75%)
  V6 >= 85% of each week's top-10 half-PPR games score below zero
  V7 doubling the opportunity part raises the score for >= 80% of
     below-median pool lines and <= 40% (QB 50%) of above-median ones
  V8 part-timers are <= 25% (QB 10%) of the top player-seasons by points per
     appearance
  I1 (tranche 3, replaces V6 in the frozen framework) share of each week's
     top-10 half-PPR lines at the position (among everyone who played there)
     that score below that week's usage-pool median at the position; pooled
     over the weeks evaluated. Level-invariant, unlike V6's zero line.

Everything is computed on the linear fast path (`calibration.fast_score`),
which tests verify equals the engine to the cent. Records must be loaded with
a ruleset that has every rule id a candidate uses (load with Balanced v0.4:
it is a superset of v0.2 and v0.3).
"""
from __future__ import annotations

import statistics
from collections import defaultdict

from leaguepage.worstball import calibration as cb

SKILL = ("QB", "RB", "WR", "TE")
MIN_OPP = {"QB": 15, "RB": 8, "WR": 5, "TE": 4}
VOLUME_BANDS = {"QB": ((1, 14), (30, 999)), "RB": ((1, 6), (15, 999)), "WR": ((1, 3), (7, 999)),
                "TE": ((1, 2), (6, 999))}
TOP_N = {"QB": 12, "RB": 24, "WR": 24, "TE": 12}
CALIBRATION_SEASONS = (2022, 2023, 2024)
# Rules that scale with opportunities at fixed efficiency (V7's "opportunity part").
OPPORTUNITY_RULES = ("pass_attempt", "pass_incompletion", "pass_completion", "pass_yard", "sack_taken",
                     "rush_attempt", "rush_yard", "target", "target_no_catch", "reception", "rec_yard", "drop")


def _g(r, k) -> float:
    return r.q.get(k) or 0


def targets(r) -> float:
    return _g(r, "reception") + _g(r, "target_no_catch")


def attempts(r) -> float:
    return _g(r, "pass_completion") + _g(r, "pass_incompletion")


def opportunities(r) -> float:
    if r.pos == "QB":
        return attempts(r) + _g(r, "sack_taken") + _g(r, "rush_attempt")
    if r.pos == "RB":
        return _g(r, "rush_attempt") + targets(r)
    if r.pos in ("WR", "TE"):
        return targets(r) + _g(r, "rush_attempt")
    return 0


def efficiency(r) -> float | None:
    if r.pos == "QB":
        a = attempts(r)
        return _g(r, "pass_yard") / a if a else None
    if r.pos == "RB":
        o = _g(r, "rush_attempt") + targets(r)
        return (_g(r, "rush_yard") + _g(r, "rec_yard")) / o if o else None
    if r.pos in ("WR", "TE"):
        t = targets(r)
        return _g(r, "rec_yard") / t if t else None
    return None


def _season_eff(rows, pos):
    if pos == "QB":
        a = sum(attempts(x) for x in rows)
        return sum(_g(x, "pass_yard") for x in rows) / a if a else None
    if pos == "RB":
        o = sum(_g(x, "rush_attempt") + targets(x) for x in rows)
        return sum(_g(x, "rush_yard") + _g(x, "rec_yard") for x in rows) / o if o else None
    t = sum(targets(x) for x in rows)
    return sum(_g(x, "rec_yard") for x in rows) / t if t else None


def _slope(xs, ys):
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    den = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if den else float("nan")


def prepare(recs, cuts: dict | None = None) -> dict:
    """Pool membership and the frozen 2022-24 efficiency terciles/medians.
    `cuts` reuses terciles already computed from 2022-24 (bootstrap resamples
    of later weeks do not carry the calibration seasons)."""
    pools = cb.pools(recs)
    inpool = {(k[0], k[1], r.pid, r.pos) for k, pm in pools.items() for rows in pm.values() for r in rows}
    team_games: dict = defaultdict(int)
    for r in recs:
        if r.pos == "DEF":
            team_games[(r.season, r.team)] += 1
    played = []
    for r in recs:
        if r.played and r.pos in SKILL:
            played.append((r, (r.season, r.week, r.pid, r.pos) in inpool, opportunities(r), efficiency(r)))
    if cuts is not None:
        return {"pools": pools, "played": played, "team_games": team_games, "cuts": cuts}
    cuts = {}
    for pos in SKILL:
        xs = [e for r, pool, o, e in played if r.season in CALIBRATION_SEASONS and r.pos == pos and pool
              and e is not None and o >= MIN_OPP[pos]]
        cuts[pos] = (cb._pct(xs, 1 / 3), cb._pct(xs, .5), cb._pct(xs, 2 / 3)) if xs else None
    return {"pools": pools, "played": played, "team_games": team_games, "cuts": cuts}


def evaluate(prep: dict, coefs: dict, seasons) -> dict:
    seasons = set(seasons)
    score = lambda r: cb.fast_score(r, coefs)   # noqa: E731
    rows = [(r, pool, o, e, score(r)) for r, pool, o, e in prep["played"] if r.season in seasons]
    wk_med = {}
    for (s, w), pm in prep["pools"].items():
        if s in seasons:
            for pos in SKILL:
                if pm.get(pos):
                    wk_med[(s, w, pos)] = statistics.median(score(x) for x in pm[pos])
    by_season: dict = defaultdict(list)
    for row in rows:
        r = row[0]
        by_season[(r.season, r.pid, r.pos)].append(row)
    out = {}
    for pos in SKILL:
        if prep["cuts"][pos] is None:
            continue
        lo, md, hi = prep["cuts"][pos]
        mine = [x for x in rows if x[0].pos == pos]
        low = [x for x in mine if x[3] is not None and x[3] < lo]
        high = [x for x in mine if x[3] is not None and x[3] >= hi]
        (a1, b1), (a2, b2) = VOLUME_BANDS[pos]
        lv = [x[4] for x in low if a1 <= x[2] <= b1]
        hv = [x[4] for x in low if a2 <= x[2] <= b2]
        m = {"V1_slope": _slope([x[2] for x in low], [x[4] for x in low]),
             "V1_gap": statistics.fmean(hv) - statistics.fmean(lv) if hv and lv else float("nan"),
             "V2_slope": _slope([x[2] for x in high], [x[4] for x in high])}
        reg, part = [], []
        for (s, pid, p), prow in by_season.items():
            if p != pos:
                continue
            team = statistics.mode(x[0].team for x in prow)
            tg = prep["team_games"].get((s, team), 17)
            share = sum(x[1] for x in prow) / len(prow)
            e = _season_eff([x[0] for x in prow], pos)
            per_week = sum(x[4] for x in prow) / tg
            if len(prow) >= 8 and share >= .6 and e is not None and e < md:
                reg.append((per_week, sum(x[4] for x in prow) / len(prow)))
            elif share <= .25:
                part.append(per_week)
        m["V3_gap"] = (statistics.fmean(x[0] for x in reg) - statistics.fmean(part)) if reg and part else float("nan")
        m["V3_ppa"] = statistics.fmean(x[1] for x in reg) if reg else float("nan")
        m["n_regular_inefficient"] = len(reg)
        fit = [x for x in mine if x[1] and x[3] is not None and x[2] >= MIN_OPP[pos]]
        w = [x[2] for x in fit]
        xs = [x[3] for x in fit]
        ys = [x[4] / x[2] for x in fit]
        sw = sum(w)
        mx = sum(a * b for a, b in zip(w, xs)) / sw
        my = sum(a * b for a, b in zip(w, ys)) / sw
        b = sum(wi * (xi - mx) * (yi - my) for wi, xi, yi in zip(w, xs, ys)) / \
            sum(wi * (xi - mx) ** 2 for wi, xi in zip(w, xs))
        m["break_even"] = mx - my / b if b else float("nan")
        m["V4_dev"] = m["break_even"] / md - 1
        non = [x for x in mine if not x[1]]
        m["V5"] = sum(x[4] > wk_med[(x[0].season, x[0].week, pos)] for x in non
                      if (x[0].season, x[0].week, pos) in wk_med) / len(non) if non else float("nan")
        weekly: dict = defaultdict(list)
        for x in mine:
            weekly[(x[0].season, x[0].week)].append(x)
        top = [x for wrows in weekly.values() for x in sorted(wrows, key=lambda z: -z[0].half_ppr)[:10]]
        m["V6"] = sum(x[4] < 0 for x in top) / len(top)
        ranked = [x for x in top if (x[0].season, x[0].week, pos) in wk_med]
        m["I1"] = (sum(x[4] < wk_med[(x[0].season, x[0].week, pos)] for x in ranked) / len(ranked)
                   if ranked else float("nan"))
        pool = [x for x in mine if x[1] and x[3] is not None]
        base = lambda r: sum(coefs.get(k, 0.0) * _g(r, k) for k in OPPORTUNITY_RULES)   # noqa: E731
        below = [x for x in pool if x[3] < md]
        above = [x for x in pool if x[3] >= md]
        m["V7_ineff"] = sum(base(x[0]) > 0 for x in below) / len(below) if below else float("nan")
        m["V7_eff"] = sum(base(x[0]) > 0 for x in above) / len(above) if above else float("nan")
        tops = []
        for s in seasons:
            cand = [(statistics.fmean(x[4] for x in prow), sum(x[1] for x in prow) / len(prow))
                    for (ss, pid, p), prow in by_season.items() if ss == s and p == pos and len(prow) >= 6]
            tops += sorted(cand, key=lambda z: -z[0])[:TOP_N[pos]]
        m["V8"] = sum(z[1] <= .25 for z in tops) / len(tops) if tops else float("nan")
        m["checks"] = checks(pos, m)
        out[pos] = m
    out["passed"] = [k for k in ("V1", "V2", "V3", "V4", "V5", "V6", "V7", "V8")
                     if all(out[p]["checks"][k] for p in SKILL if p in out)]
    return out


def checks(pos: str, m: dict) -> dict:
    skill = pos != "QB"
    return {
        "V1": m["V1_slope"] >= (0.05 if skill else 0.0) and m["V1_gap"] >= 1.0,
        "V2": m["V2_slope"] <= -0.05,
        "V3": m["V3_gap"] >= 0.25 and m["V3_ppa"] > 0,
        "V4": abs(m["V4_dev"]) <= 0.10,
        "V5": m["V5"] <= (0.60 if skill else 0.75),
        "V6": m["V6"] >= 0.85,
        "V7": m["V7_ineff"] >= 0.80 and m["V7_eff"] <= (0.40 if skill else 0.50),
        "V8": m["V8"] <= (0.25 if skill else 0.10),
    }
