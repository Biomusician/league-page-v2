"""Rebuild past preseason Worst Ball draft boards and grade them against the
realised season; fit the blend weights by leave-one-season-out selection.

Not to be confused with leaguepage/worstball/backtest.py (a framework-pinned
module about rulesets, unrelated to drafting).

For a target season S:
  board     the pipeline's board (blend -> value -> tiers) built from a
            preseason projection set and history strictly before S
  realised  valuation.season_value(recs, coefs, S): retrospective VALUE per
            player (DST keyed by team), matched to the board by key
  metrics   per position and overall: Spearman of predicted vs realised VALUE
            over every player the preseason set projects (spearman_common,
            the fit objective), over the players in either top-`depth` list
            (spearman; Berkson-biased low, comparative only), over the
            method's own top-depth, top-N precision (N = league starters),
            tier monotonicity, ppg calibration
  baselines projection-only (weights all 1), history-only (weights all 0),
            Sleeper ADP order, half-PPR projection order, last season's
            realised VALUE carried forward

Leakage rules (enforced by guard_preseason / guard_history, tested):
  - history holds only seasons < S
  - the season-S projection is a WEEKLY projection for week 1. Sleeper's past
    season-total rows were edited through the season (2023's last_modified is
    2024-01-08), so they would grade a board on information it never had
  - realised season-S records never reach the board builder; they are read
    only by realised_values
  - a week-1 set whose newest row was modified after the week-1 cutoff
    (pipeline.week1_cutoff: last week-1 game day + 7), or that cannot be
    dated at all (no schedule, no row dates), is refused unless the caller
    accepts it explicitly (CLI --allow-late). 2025's rows carry 2025-10-06.
  - EVERY past week-1 set post-dates its own week-1 kickoff (Sleeper stamps
    the rows after Monday night), so none can prove it was not touched up
    after the games; RB rush TDs fit week 1 better than week 2 in 2024-2026.
    The report says so (projection_timing) and re-grades every method on
    realised weeks 2+ (weeks_2plus). For 2027, snapshot week 1 before kickoff.
  - a retrospective week-1 set holds only the players Sleeper projected for
    week 1 (post-draft depth charts, week-1 inactives). It is refused unless
    pipeline.prepare_pool widened it with last season's regulars it left
    out; the widened pool is the grading universe (spearman_common) and the
    week-1-only pool is reported beside it (spearman_common_w1) to show the
    optimism, never fitted on
  - the board builder receives the target season explicitly; pipeline
    refuses history at or after it
  - fit metrics per season are held out (LOSO weights, leave-one-out SD);
    in-sample numbers are labelled. A non-fit run marks seasons the weights
    file was fitted on as IN-SAMPLE
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
import math
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from leaguepage.worstball import calibration as cb
from leaguepage.worstball import rules
from leaguepage.worstball import stats as st
from leaguepage.worstball import valuation as vl
from leaguepage.worstball.draftprep.model import POSITIONS, SRC_SLEEPER_SEASON, ProjPlayer, ValuedPlayer

ROOT = Path(__file__).resolve().parents[3]
EXTRACT = ROOT / "config" / "worstball" / "lab" / "extraction_base.json"
WEIGHTS_PATH = ROOT / "config" / "worstball" / "draftprep" / "weights.json"
METHOD = "draftprep-backtest-1"

# The blend's weight groups: the share of each stat group taken from the
# projection (1) rather than the player's shrunk history (0). DST volume
# (points and yards allowed) is its own group: a week-1 row prices a single
# opponent, and lumping it with player volume let DEF alone drag the shared
# volume share to 0 in the first fit (player ranks preferred 1).
# Touchdowns and kicking stay at blend.DEFAULT_GROUPS (a 5^6 grid is too slow).
WEIGHT_GROUPS = ("volume", "dst_volume", "efficiency", "mistakes")
GRID = (0.0, 0.25, 0.5, 0.75, 1.0)
PRESEASON_WEEK = 1
# Ranking depth per position: a board is judged on the players a drafter would
# actually choose among, plus anyone who turned out to matter (the union).
POS_DEPTH = {"QB": 30, "RB": 60, "WR": 60, "TE": 30, "K": 20, "DEF": 20}
# top-N precision uses the league's starters (12 teams); FLEX is left out
# because it is shared across RB/WR/TE
TOP_N = dict(cb.SLOTS_12)
# A ppg calibration needs a real per-game number; one or two games is noise.
MIN_CAL_APPS = 4


class LeakageError(ValueError):
    pass


@dataclass
class Preseason:
    """A preseason projection set for one target season."""
    season: int
    week: int | None                 # weekly projection week; None = season-total rows
    players: list = field(default_factory=list)      # list[ProjPlayer]
    half_ppr: dict = field(default_factory=dict)     # key -> projected half-PPR points per game (baseline only)
    last_modified: str | None = None                 # newest row's last_modified (ISO date/time)
    cutoff: str | None = None                        # latest honest last_modified for this set (ISO)
    source: str = ""                                 # provenance note
    kickoff: str | None = None                       # first week-1 game day (ISO); None = not scheduled yet
    retrospective: bool = False                      # snapshot retrieved on/after kickoff (every past season)
    extra_adp: dict = field(default_factory=dict)    # key -> ADP of rows that projected nothing
    added: set = field(default_factory=set)          # keys pipeline.prepare_pool added (absent at week 1)
    widened: bool = False                            # prepare_pool ran on this retrospective set
    allow_late: bool = False                         # caller accepted rows dated after the cutoff (or no cutoff)


# --- leakage guards -----------------------------------------------------------------

def _season_of(item) -> int:
    if isinstance(item, dict):
        return int(item["season"])
    return int(item.season)


def guard_history(history, season: int) -> list:
    """History must be strictly before the target season; raises LeakageError."""
    bad = sorted({_season_of(h) for h in history if _season_of(h) >= season})
    if bad:
        raise LeakageError(f"history for a {season} board holds seasons {bad}; only seasons < {season} are allowed")
    return list(history)


def guard_preseason(pre: Preseason, season: int) -> Preseason:
    """The season-S projection may only be the week-1 weekly projection for S."""
    if pre.season != season:
        raise LeakageError(f"projection set is for {pre.season}, target is {season}")
    if pre.week != PRESEASON_WEEK:
        kind = "season-total rows" if pre.week is None else f"week {pre.week}"
        raise LeakageError(f"{season} board must use the week-{PRESEASON_WEEK} weekly projection, not {kind}")
    leaked = sorted({p.key for p in pre.players if SRC_SLEEPER_SEASON in (p.sources or {}).values()})
    if leaked:
        raise LeakageError(f"{len(leaked)} players carry season-row stats ({SRC_SLEEPER_SEASON}), "
                           f"which were updated through the season, e.g. {leaked[:3]}")
    if not pre.allow_late:
        # an unknown cutoff or an undated set cannot be checked, so it is refused, not waved through
        if pre.cutoff is None or not pre.last_modified:
            raise LeakageError(f"{season} week-1 set cannot be dated against week 1 (cutoff {pre.cutoff}, "
                               f"last_modified {pre.last_modified}); accept it explicitly (--allow-late) or "
                               f"restore the schedule")
        if pre.last_modified > pre.cutoff:
            raise LeakageError(f"projection last_modified {pre.last_modified} is after the cutoff {pre.cutoff}")
    if pre.retrospective and not pre.widened:
        raise LeakageError(f"the {season} week-1 set was fetched after week 1 and still holds only the players "
                           f"Sleeper projected for week 1 (post-draft depth charts and inactives); build it with "
                           f"pipeline.load_preseason(..., history=...) so the pool is widened")
    return pre


# --- realised VALUE -----------------------------------------------------------------

def charted_coefs(ruleset: rules.Ruleset) -> dict:
    """rule id -> float coefficient over the CHARTED profile (player + DST)."""
    rs = ruleset.rules_for(st.PLAYER, "CHARTED") + ruleset.rules_for(st.DST, "CHARTED")
    return {r.id: float(r.coefficient) for r in rs}


def check_rule_ids(ruleset: rules.Ruleset, extract: str | Path = EXTRACT) -> None:
    """Population quantities are keyed by the extraction base's rule ids, so a
    ruleset can only be scored on them if its ids count the same stats."""
    base = {r.id: (r.stat, r.entity) for r in rules.load_ruleset(extract).rules}
    bad = [r.id for r in ruleset.rules if base.get(r.id) != (r.stat, r.entity)]
    if bad:
        raise ValueError(f"{ruleset.key}: rule ids not scorable on the extraction base: {sorted(bad)}")


def load_realised_recs(seasons: list[int]) -> list:
    """Realised Recs for `seasons`: the candidate lab's population cache when it
    is current (it covers 2022-2026), else a fresh extraction. Read-only on
    nflverse caches; never touches the League Page database."""
    want = set(seasons)
    try:
        from scripts import candidate_lab_worstball as lab
        if want <= set(lab.SEASONS):
            return [r for r in lab.population() if r.season in want]
    except ImportError:
        pass
    return cb.load_population(sorted(want), rules.load_ruleset(EXTRACT))


def realised_values(recs, coefs: dict, season: int, from_week: int = 1) -> dict:
    """key -> realised row ({"pid","pos","value","ppa","apps",...}) for `season`,
    counting weeks >= from_week (2 for the sensitivity run that keeps week 1,
    which a post-kickoff week-1 row may know about, from scoring)."""
    cur = [r for r in recs if r.season == season and r.week >= from_week]
    return {r["pid"]: r for r in vl.season_value(cur, coefs, season)["rows"]}


# --- metrics ------------------------------------------------------------------------

def rank_avg(xs: list[float]) -> list[float]:
    """1-based ranks, ties sharing their average rank."""
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float:
    """Spearman rho (Pearson of average ranks); nan when undefined."""
    if len(xs) != len(ys):
        raise ValueError("spearman needs equal-length lists")
    if len(xs) < 3:
        return float("nan")
    rx, ry = rank_avg(xs), rank_avg(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    if sxx == 0 or syy == 0:
        return float("nan")
    return sxy / math.sqrt(sxx * syy)


def top_n_precision(pred: dict, real: dict, n: int) -> float:
    """Share of the predicted top n that finished in the realised top n.
    pred/real: key -> score (higher is better); keys missing from real count as 0."""
    if n <= 0 or not pred:
        return float("nan")
    top_p = sorted(pred, key=lambda k: (-pred[k], k))[:n]
    top_r = set(sorted(real, key=lambda k: (-real[k], k))[:n])
    return sum(k in top_r for k in top_p) / len(top_p)


def tier_monotonicity(tiers: dict, real: dict) -> dict:
    """tiers: key -> tier (int >= 1; others ignored); real: key -> realised VALUE
    (missing = 0, a player who never appeared). Mean realised VALUE must fall
    from each tier to the next; a violation is a later tier whose mean is not lower."""
    groups: dict = defaultdict(list)
    for k, t in tiers.items():
        if isinstance(t, int) and not isinstance(t, bool) and t >= 1:
            groups[t].append(real.get(k, 0.0))
    ts = sorted(groups)
    means = {t: statistics.fmean(groups[t]) for t in ts}
    viol = [[a, b] for a, b in zip(ts, ts[1:]) if means[b] >= means[a]]
    return {"means": {str(t): round(means[t], 3) for t in ts}, "n": {str(t): len(groups[t]) for t in ts},
            "violations": viol, "n_violations": len(viol), "pairs": max(len(ts) - 1, 0)}


def ppg_calibration(rows: list[tuple[float, float, float]]) -> dict:
    """rows: (predicted ppg, predicted sd, realised ppg). Error = realised - predicted."""
    if not rows:
        return {"n": 0, "mean_error": None, "mae": None, "within_1sd": None}
    err = [r - p for p, _, r in rows]
    inside = [abs(r - p) <= sd for p, sd, r in rows if sd and sd > 0]
    return {"n": len(rows), "mean_error": round(statistics.fmean(err), 3),
            "mae": round(statistics.fmean(abs(e) for e in err), 3),
            "within_1sd": round(statistics.fmean(inside), 3) if inside else None}


def _round(x):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(x, 4)


def evaluate_order(scores: dict, realised: dict, depth: dict | None = None,
                   universe: dict | None = None, universe_w1: dict | None = None) -> dict:
    """Grade an ordering. scores: key -> (pos, score), higher = drafted earlier.
    Per position the pool is the union of the top depth[pos] by score and by
    realised VALUE; an unscored player sits tied at the bottom of the scores,
    an unrealised one (never appeared) has VALUE 0.

    universe (key -> pos), when given, adds spearman_common: rho over every
    universe player at the position. The backtest passes the WIDENED
    preseason pool (universe_of), which no method chooses, so every method is
    graded on the same players with no selection on the outcome (no Berkson
    bias); that makes it the fair yardstick between a board and its baselines.
    universe_w1 adds spearman_common_w1 over the week-1 projected players
    only: that pool was cleaned by week-1 depth charts and inactives, so it
    is reported to show how much it flatters, never fitted on."""
    depth = depth or POS_DEPTH
    out, all_p, all_r = {}, [], []
    over_pred, over_real = {}, {}
    for pos in POSITIONS:
        pred = {k: s for k, (p, s) in scores.items() if p == pos}
        # a player graded at the board's position when the board has him, else his realised one
        real = {k: r["value"] for k, r in realised.items() if (scores[k][0] if k in scores else r["pos"]) == pos}
        n = depth.get(pos, 0)
        pool = set(sorted(pred, key=lambda k: (-pred[k], k))[:n]) | set(sorted(real, key=lambda k: (-real[k], k))[:n])
        floor = min(pred.values()) - 1.0 if pred else 0.0
        xs = [pred.get(k, floor) for k in sorted(pool)]
        ys = [real.get(k, 0.0) for k in sorted(pool)]
        all_p += xs
        all_r += ys
        over_pred.update(pred)
        over_real.update(real)
        # matched-only rho separates ranking skill from roster turnover (rookies,
        # players who never appeared), which the pooled rho deliberately punishes
        both = [k for k in sorted(pool) if k in pred and k in real]
        # Selecting on "top by board OR top by outcome" biases rho downward (Berkson):
        # with a weak true link the pooled rho can turn negative. The board-top rho
        # selects on the board alone, which only attenuates.
        top = sorted(pred, key=lambda k: (-pred[k], k))[:n]
        out[pos] = {"n": len(pool), "spearman": _round(spearman(xs, ys)),
                    "n_matched": len(both),
                    "spearman_matched": _round(spearman([pred[k] for k in both], [real[k] for k in both])),
                    "spearman_board_top": _round(spearman([pred[k] for k in top], [real.get(k, 0.0) for k in top])),
                    "precision": _round(top_n_precision(pred, real, TOP_N.get(pos, 0)))}
        for suffix, uni in (("", universe), ("_w1", universe_w1)):
            if uni is None:
                continue
            common = sorted(k for k, p in uni.items() if p == pos)
            out[pos]["n_common" + suffix] = len(common)
            out[pos]["spearman_common" + suffix] = _round(spearman([pred.get(k, floor) for k in common],
                                                                   [real.get(k, 0.0) for k in common]))
    out["overall"] = {"n": len(all_p), "spearman": _round(spearman(all_p, all_r)),
                      "precision": _round(top_n_precision(over_pred, over_real, sum(TOP_N.values())))}
    vals = [out[p]["spearman"] for p in POSITIONS if out[p]["spearman"] is not None]
    out["mean_pos_spearman"] = _round(statistics.fmean(vals)) if vals else None
    for suffix, uni in (("", universe), ("_w1", universe_w1)):
        if uni is not None:
            vals = [out[p]["spearman_common" + suffix] for p in POSITIONS
                    if out[p].get("spearman_common" + suffix) is not None]
            out["mean_pos_spearman_common" + suffix] = _round(statistics.fmean(vals)) if vals else None
    return out


def universe_of(pre: Preseason) -> dict:
    """key -> pos for the whole preseason pool: every projected player plus
    the regulars pipeline.prepare_pool added because the week-1 set left them
    out. Built independently of week-1 status, so it is the grading pool."""
    return {p.key: p.pos for p in pre.players if p.per_game or p.key in pre.added}


def universe_week1(pre: Preseason) -> dict:
    """key -> pos for the players the week-1 set projects (the old, flattering pool)."""
    return {p.key: p.pos for p in pre.players if p.per_game}


def evaluate_board(board: list[ValuedPlayer], realised: dict, depth: dict | None = None,
                   universe: dict | None = None, universe_w1: dict | None = None) -> dict:
    """evaluate_order on VALUE plus tier monotonicity and ppg calibration."""
    depth = depth or POS_DEPTH
    out = evaluate_order({v.player.key: (v.player.pos, v.value) for v in board}, realised, depth, universe,
                         universe_w1)
    real = {k: r["value"] for k, r in realised.items()}
    out["tiers_overall"] = tier_monotonicity({v.player.key: v.tier for v in board}, real)
    out["tiers_pos"] = {}
    cal_rows: dict = defaultdict(list)
    for pos in POSITIONS:
        mine = [v for v in board if v.player.pos == pos]
        out["tiers_pos"][pos] = tier_monotonicity({v.player.key: v.pos_tier for v in mine}, real)
        top = sorted(mine, key=lambda v: (-v.value, v.player.key))[:depth.get(pos, 0)]
        for v in top:
            r = realised.get(v.player.key)
            if r and r["apps"] >= MIN_CAL_APPS:
                cal_rows[pos].append((v.ppg, v.ppg_sd, r["ppa"]))
    out["calibration"] = {pos: ppg_calibration(cal_rows[pos]) for pos in POSITIONS}
    out["calibration"]["overall"] = ppg_calibration([x for pos in POSITIONS for x in cal_rows[pos]])
    out["tier_violations"] = out["tiers_overall"]["n_violations"] + sum(
        t["n_violations"] for t in out["tiers_pos"].values())
    return out


def residuals(board: list[ValuedPlayer], realised: dict, depth: dict | None = None) -> dict:
    """pos -> [realised ppg - predicted ppg] over each position's top-depth board players
    with at least MIN_CAL_APPS appearances (the input to the ppg SD fit)."""
    depth = depth or POS_DEPTH
    out: dict = defaultdict(list)
    for pos in POSITIONS:
        mine = sorted((v for v in board if v.player.pos == pos), key=lambda v: (-v.value, v.player.key))
        for v in mine[:depth.get(pos, 0)]:
            r = realised.get(v.player.key)
            if r and r["apps"] >= MIN_CAL_APPS:
                out[pos].append(r["ppa"] - v.ppg)
    return dict(out)


# --- the board ----------------------------------------------------------------------

def default_build_board(players: list[ProjPlayer], history, ruleset, league: dict, weights: dict,
                        ppg_sd: dict | None = None, *, season: int) -> list[ValuedPlayer]:
    """The real pipeline (pipeline.build_board: history priors -> blend ->
    value -> tiers), the same code the CLI board uses. The board-builder
    contract passes the target season explicitly; it is never inferred from
    the history. Imported lazily: pipeline imports this module for Preseason."""
    from leaguepage.worstball.draftprep import pipeline
    # history is passed through as-is: pipeline caches priors per history list
    return pipeline.build_board(players, history, ruleset, league, weights, ppg_sd, season=season)


def uniform_weights(w: float, groups=WEIGHT_GROUPS) -> dict:
    return {g: w for g in groups}


# Tier separations the backtest grades (tiers.MIN_SEPARATION is chosen from these).
TIER_SEP_GRID = (0.25, 0.5, 0.75, 1.0)


def tier_sensitivity(board: list[ValuedPlayer], realised: dict, grid=TIER_SEP_GRID) -> dict:
    """min_sep -> tier monotonicity totals when the board is re-tiered at it:
    adjacent tier pairs testable (overall + per position), violations, tier
    counts. Re-tiers the board in place; call it after the board is graded."""
    from leaguepage.worstball.draftprep import tiers as tr
    real = {k: r["value"] for k, r in realised.items()}
    out = {}
    for ms in grid:
        tr.assign(board, min_sep=ms)
        ov = tier_monotonicity({v.player.key: v.tier for v in board}, real)
        pos = {p: tier_monotonicity({v.player.key: v.pos_tier for v in board if v.player.pos == p}, real)
               for p in POSITIONS}
        out[str(ms)] = {"pairs": ov["pairs"] + sum(t["pairs"] for t in pos.values()),
                        "violations": ov["n_violations"] + sum(t["n_violations"] for t in pos.values()),
                        "overall_tiers": len(ov["n"]),
                        "pos_tiers": {p: len(t["n"]) for p, t in pos.items()}}
    return out


def backtest_season(season: int, pre: Preseason, history, recs, ruleset, league: dict, weights: dict, *,
                    build_board: Callable = default_build_board, ppg_sd: dict | None = None,
                    depth: dict | None = None, groups=WEIGHT_GROUPS, baselines: bool = True) -> dict:
    """Grade the season-S board built with `weights` (and the baselines)
    against realised S. `recs` are realised Recs (any seasons); only season S
    (to grade) and S-1 (last-season baseline) are read from them, and never
    by the board builder.

    With baselines it also reports (a) every method re-graded on realised
    weeks 2+ only ("weeks_2plus"): a week-1 row stamped after the week-1
    games could know week-1 inactives or outcomes, and this keeps week 1 from
    scoring; (b) tier monotonicity at each TIER_SEP_GRID separation."""
    guard_preseason(pre, season)
    hist = guard_history(history, season)
    coefs = charted_coefs(ruleset)
    realised = realised_values(recs, coefs, season)
    board = build_board(pre.players, hist, ruleset, league, weights, ppg_sd=ppg_sd, season=season)
    uni, uni_w1 = universe_of(pre), universe_week1(pre)
    # a whole weights file carries notes and metrics; only its shares belong in the result
    out = {"season": season, "weights": dict(weights.get("groups", weights)),
           "n_board": len(board), "n_realised": len(realised), "n_universe": len(uni),
           "n_universe_week1": len(uni_w1), "n_added_absent": len(pre.added),
           "projection_timing": {"last_modified": pre.last_modified, "kickoff": pre.kickoff,
                                 "post_kickoff": bool(pre.kickoff and pre.last_modified
                                                      and pre.last_modified[:19] >= pre.kickoff[:19]),
                                 "late_accepted": pre.allow_late},
           "board": evaluate_board(board, realised, depth, uni, uni_w1)}
    if not baselines:
        return out
    orders = {"board": {v.player.key: (v.player.pos, v.value) for v in board}}
    base = {}
    # the pure ends of every blend group the board uses, not only the ones a grid searched
    from leaguepage.worstball.draftprep import blend
    all_groups = tuple(dict.fromkeys(tuple(groups) + tuple(blend.DEFAULT_GROUPS)))
    for name, w in (("projection_only", 1.0), ("history_only", 0.0)):
        b = build_board(pre.players, hist, ruleset, league, uniform_weights(w, all_groups), ppg_sd=ppg_sd,
                        season=season)
        base[name] = evaluate_board(b, realised, depth, uni, uni_w1)
        orders[name] = {v.player.key: (v.player.pos, v.value) for v in b}
    adp = {p.key: (p.pos, -p.adp) for p in pre.players if p.adp is not None}
    pos_of = {p.key: p.pos for p in pre.players}
    hp = {k: (pos_of[k], v) for k, v in pre.half_ppr.items() if k in pos_of}
    last = None
    if any(r.season == season - 1 for r in recs):
        prev = realised_values(recs, coefs, season - 1)
        last = {k: (r["pos"], r["value"]) for k, r in prev.items()}
    for name, order in (("adp", adp), ("half_ppr", hp), ("last_season_value", last)):
        base[name] = evaluate_order(order, realised, depth, uni, uni_w1) if order else None
        if order:
            orders[name] = order
    out["baselines"] = base
    try:
        later = realised_values(recs, coefs, season, from_week=PRESEASON_WEEK + 1)
    except vl.ValuationError:
        later = None
    if later is not None:
        out["weeks_2plus"] = {}
        for name, order in orders.items():
            m = evaluate_order(order, later, depth, uni)
            out["weeks_2plus"][name] = {"mean_pos_spearman_common": m.get("mean_pos_spearman_common"),
                                        **{p: m[p].get("spearman_common") for p in POSITIONS}}
    out["tier_sensitivity"] = tier_sensitivity(board, realised)
    return out


# --- fitting ------------------------------------------------------------------------

def _objective(metrics: dict) -> float:
    # The common-universe rho when the season has a projection set: the union
    # pool's Berkson bias punishes whichever weights put more weak players in
    # the top-depth, which is not the same thing as ranking worse.
    x = metrics.get("mean_pos_spearman_common", metrics.get("mean_pos_spearman"))
    return float("-inf") if x is None else x


def _rms(xs: list[float]) -> float | None:
    return math.sqrt(statistics.fmean(e * e for e in xs)) if xs else None


def fit_weights(seasons: list[int], load_inputs: Callable, recs, ruleset, league: dict, *,
                build_board: Callable = default_build_board, groups=WEIGHT_GROUPS, grid=GRID,
                depth: dict | None = None) -> dict:
    """Choose blend weights by leave-one-season-out over the grid.

    load_inputs(S) -> (Preseason, history) for target S (both guarded here).
    Objective: mean over seasons of the mean per-position Spearman of VALUE
    over the widened pool, so QB/K/DEF count as much as RB/WR. Each held-out
    season gets the weights that win on the other seasons; its residuals (out
    of sample) fit the per-position ppg SD as an RMS, so bias counts as
    uncertainty. The final weights win on every season.

    "metrics" (what a report shows per season) is HELD OUT: season S is
    graded with its LOSO weights and an SD fitted only on the other seasons'
    held-out residuals, so neither the weights nor the tiers/calibration SD
    saw S. Grading the final weights and pooled SD instead is in-sample (both
    were chosen on S); that is kept only as "metrics_in_sample", labelled.
    """
    seasons = sorted(seasons)
    if not seasons:
        raise ValueError("fit_weights needs at least one season")
    coefs = charted_coefs(ruleset)
    combos = [dict(zip(groups, c)) for c in itertools.product(grid, repeat=len(groups))]
    inputs, realised = {}, {}
    for s in seasons:
        pre, hist = load_inputs(s)
        inputs[s] = (guard_preseason(pre, s), guard_history(hist, s))
        realised[s] = realised_values(recs, coefs, s)
    universes = {s: universe_of(inputs[s][0]) for s in seasons}
    score: dict = {}
    # residuals, not boards: hundreds of whole boards would hold every
    # blended line in memory just to read the one LOSO picks
    resid_at: dict = {}
    for i, w in enumerate(combos):
        for s in seasons:
            b = build_board(inputs[s][0].players, inputs[s][1], ruleset, league, w, ppg_sd=None, season=s)
            resid_at[(i, s)] = residuals(b, realised[s], depth)
            score[(i, s)] = _objective(evaluate_order({v.player.key: (v.player.pos, v.value) for v in b},
                                                      realised[s], depth, universes[s]))

    def best(on: list[int]) -> int:
        # ties go to the earliest grid point, which keeps the choice deterministic
        return max(range(len(combos)), key=lambda i: (statistics.fmean(score[(i, s)] for s in on), -i))

    def sd_from(on: list[int]) -> dict:
        res: dict = defaultdict(list)
        for x in on:
            for pos, e in held_resid[x].items():
                res[pos] += e
        return {pos: _round(_rms(res[pos])) for pos in POSITIONS if res.get(pos)}

    loso, pick, held_resid = [], {}, {}
    for s in seasons:
        others = [x for x in seasons if x != s]
        if not others:
            break
        i = best(others)
        pick[s] = i
        loso.append({"held_out": s, "weights": combos[i],
                     "held_out_mean_pos_spearman": _round(score[(i, s)]),
                     "train_mean_pos_spearman": _round(statistics.fmean(score[(i, x)] for x in others))})
        held_resid[s] = resid_at[(i, s)]
    final = best(seasons)
    if not loso:
        # one season cannot be held out; residuals are in-sample and say so
        held_resid[seasons[0]] = resid_at[(final, seasons[0])]
    # the SD the next (unseen) season's board carries: every held-out residual
    ppg_sd = sd_from(sorted(held_resid))
    n_resid = {pos: sum(len(held_resid[x].get(pos, [])) for x in held_resid) for pos in POSITIONS}
    metrics, in_sample = {}, {}
    for s in seasons:
        pre, hist = inputs[s]
        if s in pick:
            others = [x for x in seasons if x != s]
            sd_s = sd_from(others)
            m = backtest_season(s, pre, hist, recs, ruleset, league, combos[pick[s]], build_board=build_board,
                                ppg_sd=sd_s, depth=depth, groups=groups)
            m["basis"] = (f"held out: weights chosen on {others}; ppg SD from their held-out residuals only")
            m["ppg_sd"] = sd_s
        else:
            m = backtest_season(s, pre, hist, recs, ruleset, league, combos[final], build_board=build_board,
                                ppg_sd=ppg_sd, depth=depth, groups=groups)
            m["basis"] = "IN-SAMPLE: a single season cannot be held out"
            m["ppg_sd"] = ppg_sd
        metrics[str(s)] = m
        ins = backtest_season(s, pre, hist, recs, ruleset, league, combos[final], build_board=build_board,
                              ppg_sd=ppg_sd, depth=depth, groups=groups, baselines=False)
        ins["basis"] = "IN-SAMPLE: final weights and pooled SD were both fitted on this season"
        in_sample[str(s)] = ins
    return {"method": METHOD, "weights": combos[final], "groups": list(groups), "grid": list(grid),
            "seasons": seasons,
            "objective": "mean over seasons of mean per-position Spearman(VALUE) over the season's widened "
                         "preseason pool (spearman_common: week-1 projected players plus last season's "
                         "regulars the week-1 set left out)",
            "objective_value": _round(statistics.fmean(score[(final, s)] for s in seasons)),
            "loso": loso, "loso_mean_held_out": _round(statistics.fmean(
                x["held_out_mean_pos_spearman"] for x in loso if x["held_out_mean_pos_spearman"] is not None))
            if any(x["held_out_mean_pos_spearman"] is not None for x in loso) else None,
            "ppg_sd": ppg_sd, "ppg_sd_basis": "held-out residuals (LOSO)" if loso else "in-sample residuals (1 season)",
            "n_residuals": n_resid,
            "ruleset": {"key": ruleset.key, "fingerprint": ruleset.fingerprint},
            "sources": {s: inputs[s][0].source for s in seasons},
            "metrics": metrics, "metrics_in_sample": in_sample}


METRIC_KEYS = ("spearman_common", "spearman_common_w1", "spearman", "spearman_board_top", "spearman_matched",
               "precision")
MEAN_KEYS = ("mean_pos_spearman_common", "mean_pos_spearman_common_w1", "mean_pos_spearman")


def pooled(results: list[dict]) -> dict:
    """Seasons pooled: method -> pos (and "overall") -> metric -> mean over the
    seasons where it is defined, with "seasons" counting them. A method is the
    board or a baseline name. Pooling is a plain mean of per-season values,
    not a re-ranking across seasons (each season's realised scale differs)."""
    acc: dict = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for res in results:
        methods = {"board": res["board"], **{k: v for k, v in (res.get("baselines") or {}).items() if v}}
        for name, m in methods.items():
            for pos in list(POSITIONS) + ["overall"]:
                for key in METRIC_KEYS:
                    x = (m.get(pos) or {}).get(key)
                    if x is not None:
                        acc[name][pos][key].append(x)
            for key in MEAN_KEYS:
                if m.get(key) is not None:
                    acc[name][key]["value"].append(m[key])
    out: dict = {}
    for name, by_pos in acc.items():
        out[name] = {}
        for pos, by_key in by_pos.items():
            out[name][pos] = {k: round(statistics.fmean(v), 4) for k, v in by_key.items()}
            out[name][pos]["seasons"] = max(len(v) for v in by_key.values())
    return out


FITTED_NOTE = ("Blend weights for leaguepage/worstball/draftprep/blend.py, FITTED by "
               "scripts/draft_prep_worstball.py backtest --fit (leave-one-season-out over week-1 preseason "
               "boards). groups: the share of each stat group taken from the projection (1) rather than the "
               "shrunk history prior (0); groups listed in provenance.groups_not_fitted are blend defaults. "
               "uncertainty: season-level SD of Worst Ball points per game played by position, the RMS of "
               "held-out residuals. Rerun the fit after any change to blend, value or history.")


def write_weights(path: str | Path, fit: dict) -> dict:
    """Merge a fit_weights result into weights.json (other keys kept), in the
    shape blend.load_weights reads: fitted shares go into "groups" (groups the
    grid did not search keep their current value, else blend's default) and
    the fitted SDs into "uncertainty" (a position with no residuals keeps its
    current SD). One copy of each number, so the board and the file cannot
    disagree."""
    from leaguepage.worstball.draftprep import blend
    path = Path(path)
    doc = {}
    if path.exists():
        doc = json.loads(path.read_text(encoding="utf-8"))
    # groups the grid did not search were blend's defaults during the fit, so
    # they are written as such; keeping an older file value would describe a
    # board nobody graded
    groups = dict(blend.DEFAULT_GROUPS)
    groups.update(fit["weights"])
    sd = dict(doc.get("uncertainty") or {})
    sd.update({pos: v for pos, v in (fit["ppg_sd"] or {}).items() if v is not None})
    for stale in ("weights", "ppg_sd"):
        doc.pop(stale, None)
    doc.update({
        "version": f"{METHOD}/{dt.date.today().isoformat()}",
        "fitted": True,
        "note": FITTED_NOTE,
        "groups": groups,
        "uncertainty": sd,
        "seasons": fit["seasons"],
        "metrics": {"objective": fit["objective"], "objective_value": fit["objective_value"],
                    "loso": fit["loso"], "loso_mean_held_out": fit["loso_mean_held_out"],
                    "per_season_basis": "held out (LOSO weights, leave-one-season-out SD)",
                    "per_season": fit["metrics"],
                    "in_sample_mean_pos_spearman_common": {
                        s: m["board"].get("mean_pos_spearman_common")
                        for s, m in (fit.get("metrics_in_sample") or {}).items()}},
        "provenance": {"method": fit["method"], "fitted_at": dt.date.today().isoformat(),
                       "groups": fit["groups"], "grid": fit["grid"],
                       "groups_not_fitted": sorted(set(groups) - set(fit["weights"])),
                       "uncertainty": "RMS of held-out season-level residuals (realised ppa - predicted ppg)",
                       "ppg_sd_basis": fit["ppg_sd_basis"],
                       "n_residuals": fit["n_residuals"], "ruleset": fit["ruleset"],
                       "projection_sources": {str(k): v for k, v in fit["sources"].items()},
                       "realised": "valuation.season_value on calibration.load_population "
                                   "(config/worstball/lab/extraction_base.json), CHARTED coefficients",
                       "leakage": "history < S; season-S projection = week-1 weekly rows only, pool widened "
                                  "by last season's regulars absent at week 1; positions as last charted"},
    })
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return doc
