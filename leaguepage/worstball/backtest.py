"""Backtests, sensitivity analysis and candidate profiles over the historical population.

Pass bands are fixed here, before any candidate is tuned (recon F):

  vor_parity     every position's VOR share within 0.5x-2x of its half-PPR share
  negatives      at most 35% of hindsight starters score below zero, per position
  volume         at least 65% of each week's top-24 RB/WR/TE scores come from the
                 weekly usage pool (the "heavily used starter" target)
  spread         simulated team-week SD between 0.7x and 1.1x half-PPR
  qb_weight      QB at most 30% of team-week variance
  kdst_weight    K + DST at most 30% of team-week variance
  predictable    mean weekly predictability at least 0.6x half-PPR's

Tuning uses 2022-2024 only. 2025 is checked once, untouched, as the held-out
season; 2026 (weeks 1-12) is reported, never tuned on.
"""
from __future__ import annotations

import itertools
import statistics
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_EVEN

from leaguepage.worstball import calibration as cb
from leaguepage.worstball import rules

TUNE = [2022, 2023, 2024]
HOLDOUT = [2025]
REPORT_ONLY = [2026]

KICK_DST = ("fg_miss_0_29", "fg_miss_30_39", "fg_miss_40_49", "fg_miss_50_59", "fg_miss_60_plus", "fg_blocked",
            "xp_miss", "xp_blocked", "fg_made", "xp_made", "dst_points_allowed", "dst_yards_allowed",
            "dst_baseline", "dst_sack", "dst_int", "dst_fumble_rec", "dst_safety", "dst_blocked_kick",
            "dst_def_td", "dst_st_td", "dst_conv_return")
VOLUME_RULES = ("pass_incompletion", "rush_attempt", "target_no_catch")
YARD_RULES = ("pass_yard", "rush_yard", "rec_yard")
TD_RULES = ("pass_td", "rush_td", "rec_td", "return_td", "two_pt", "dst_def_td", "dst_st_td")
PASS_RULES = ("pass_incompletion", "pass_completion", "pass_yard", "pass_int", "sack_taken", "pass_td")


def top_scorer_volume_share(recs, score, seasons) -> float:
    """Share of each week's top-24 RB/WR/TE scores (all players who played) that are usage-pool players."""
    pool_ids = defaultdict(set)
    for key, pm in cb.pools([r for r in recs if r.season in seasons]).items():
        for pos in ("RB", "WR", "TE"):
            pool_ids[key] |= {r.pid for r in pm.get(pos, [])}
    by_week = defaultdict(list)
    for r in recs:
        if r.season in seasons and r.played and r.pos in ("RB", "WR", "TE"):
            by_week[(r.season, r.week)].append(r)
    hit = total = 0
    for key, rows in by_week.items():
        top = sorted(rows, key=lambda r: (-score(r), r.pid))[:24]
        hit += sum(1 for r in top if r.pid in pool_ids[key])
        total += len(top)
    return hit / total if total else float("nan")


def variance_shares(sim: dict) -> dict:
    slot_counts = {"QB": 1, "RB": 2.5, "WR": 2.5, "TE": 1, "K": 1, "DEF": 1}   # FLEX split RB/WR
    v = {p: (sim["starter_sd_by_pos"].get(p, 0) ** 2) * n for p, n in slot_counts.items()}
    tot = sum(v.values()) or 1.0
    return {p: x / tot for p, x in v.items()}


def evaluate(recs, ruleset: rules.Ruleset, seasons: list[int], *, simulate: bool = True, leagues: int = 8,
             half_ppr_cache: dict | None = None) -> dict:
    c = cb.coefs(ruleset)
    score = lambda r: cb.fast_score(r, c)   # noqa: E731
    hp = lambda r: r.half_ppr               # noqa: E731
    sub = [r for r in recs if r.season in seasons or r.season == min(seasons) - 1]
    pb = cb.pools([r for r in sub if r.season in seasons])
    out = {"seasons": seasons, "ruleset": ruleset.key}
    out["balance"] = cb.positional_balance(pb, score)
    hkey = tuple(seasons)
    if half_ppr_cache is not None and hkey in half_ppr_cache:
        hres = half_ppr_cache[hkey]
    else:
        hres = {"balance": cb.positional_balance(pb, hp)}
        if simulate:
            sims = [cb.simulate_season(sub, s, hp, leagues=leagues) for s in seasons if s - 1 in {r.season for r in sub}]
            hres["sim"] = _avg_sims(sims)
            sims = [cb.simulate_season(sub, s, hp, leagues=leagues, streaming=True)
                    for s in seasons if s - 1 in {r.season for r in sub}]
            hres["sim_streaming"] = _avg_sims(sims)
        hres["predict"] = cb.predictability(sub, hp, seasons)
        if half_ppr_cache is not None:
            half_ppr_cache[hkey] = hres
    out["half_ppr"] = hres
    out["categories"] = cb.category_shares(pb, ruleset)
    out["corr_half_ppr"] = cb.correlation_with_half_ppr(pb, score)
    out["volume_share"] = top_scorer_volume_share(sub, score, seasons)
    out["predict"] = cb.predictability(sub, score, seasons)
    if simulate:
        sims = [cb.simulate_season(sub, s, score, leagues=leagues) for s in seasons if s - 1 in {r.season for r in sub}]
        out["sim"] = _avg_sims(sims)
        sims = [cb.simulate_season(sub, s, score, leagues=leagues, streaming=True)
                for s in seasons if s - 1 in {r.season for r in sub}]
        out["sim_streaming"] = _avg_sims(sims)
    out["bands"] = bands(out)
    return out


def _avg_sims(sims: list[dict]) -> dict:
    if not sims:
        return {}
    keys = [k for k in sims[0] if k != "starter_sd_by_pos"]
    out = {k: statistics.fmean(s[k] for s in sims) for k in keys}
    out["starter_sd_by_pos"] = {p: statistics.fmean(s["starter_sd_by_pos"].get(p, 0) for s in sims)
                                for p in sims[0]["starter_sd_by_pos"]}
    return out


def bands(ev: dict) -> dict:
    b = {}
    hp = ev["half_ppr"]["balance"]
    ratios = {p: ev["balance"][p]["vor_share"] / hp[p]["vor_share"] if hp[p]["vor_share"] > 0 else float("inf")
              for p in cb.POSITIONS}
    b["vor_parity"] = all(0.5 <= r <= 2.0 for r in ratios.values())
    b["negatives"] = all(ev["balance"][p]["negative_share_starters"] <= 0.35 for p in cb.POSITIONS)
    b["volume"] = ev["volume_share"] >= 0.65
    if "sim" in ev and ev["sim"] and "sim" in ev["half_ppr"]:
        ratio = ev["sim"]["team_week_sd"] / ev["half_ppr"]["sim"]["team_week_sd"]
        b["spread"] = 0.7 <= ratio <= 1.1
        vs = variance_shares(ev["sim"])
        b["qb_weight"] = vs["QB"] <= 0.30
        b["kdst_weight"] = vs["K"] + vs["DEF"] <= 0.30
    pw = [ev["predict"][p] for p in cb.POSITIONS if ev["predict"][p] == ev["predict"][p]]
    ph = [ev["half_ppr"]["predict"][p] for p in cb.POSITIONS if ev["half_ppr"]["predict"][p] == ev["half_ppr"]["predict"][p]]
    b["predictable"] = statistics.fmean(pw) >= 0.6 * statistics.fmean(ph) if pw and ph else False
    b["passed"] = sum(1 for k, v in b.items() if v is True)
    b["vor_ratios"] = ratios
    b["revised"] = revised_bands(ev)
    return b


SKILL = ("QB", "RB", "WR", "TE")


def revised_bands(ev: dict) -> dict:
    """Tranche-2 refinements (Specialist B), reported BESIDE the original seven,
    never instead of them, and never used to re-grade an earlier failure:
      spread_streaming  team-week SD vs half-PPR, 0.7-1.1x, on sims whose empty
                        slots are streamed without hindsight (vacancies otherwise
                        explain ~57% of simulated Worst Ball variance)
      volume_strict     top-scorer usage-pool share >= 80% (60% is chance)
      predictable_skill skill positions only, >= 0.6x half-PPR (K/DST are noise
                        in both games and flatter the average)
    """
    r = {"volume_strict": ev["volume_share"] >= 0.80}
    a = ev.get("sim_streaming") or {}
    h = ev["half_ppr"].get("sim_streaming") or {}
    if a and h:
        r["spread_streaming_ratio"] = a["team_week_sd"] / h["team_week_sd"]
        r["spread_streaming"] = 0.7 <= r["spread_streaming_ratio"] <= 1.1
    pw = [ev["predict"][p] for p in SKILL if ev["predict"][p] == ev["predict"][p]]
    ph = [ev["half_ppr"]["predict"][p] for p in SKILL if ev["half_ppr"]["predict"][p] == ev["half_ppr"]["predict"][p]]
    r["predictable_skill_ratio"] = statistics.fmean(pw) / statistics.fmean(ph) if pw and ph else float("nan")
    r["predictable_skill"] = bool(pw and ph) and r["predictable_skill_ratio"] >= 0.6
    r["passed"] = sum(1 for k, v in r.items() if v is True)
    return r


# --- sensitivity -------------------------------------------------------------

def sensitivity(recs, ruleset: rules.Ruleset, seasons: list[int], steps=(-0.5, -0.25, 0.25, 0.5)) -> list[dict]:
    """One coefficient at a time. Impact = largest change in any position's VOR
    share (percentage points), plus the change in the FLEX RB share."""
    base_c = cb.coefs(ruleset)
    pb = cb.pools([r for r in recs if r.season in seasons])
    base = cb.positional_balance(pb, lambda r: cb.fast_score(r, base_c))
    out = []
    for rule in ruleset.rules:
        for step in steps:
            c = dict(base_c)
            c[rule.id] = base_c[rule.id] * (1 + step)
            bal = cb.positional_balance(pb, lambda r: cb.fast_score(r, c))
            shift = max(abs(bal[p]["vor_share"] - base[p]["vor_share"]) for p in cb.POSITIONS) * 100
            neg = max(abs(bal[p]["negative_share_starters"] - base[p]["negative_share_starters"])
                      for p in cb.POSITIONS) * 100
            out.append({"rule": rule.id, "step": step, "max_vor_share_shift_pp": shift,
                        "max_negative_share_shift_pp": neg,
                        "flex_rb_shift_pp": (bal["FLEX"]["RB"] - base["FLEX"]["RB"]) * 100})
    return out


def scenarios(ruleset: rules.Ruleset, team_week_sd: float) -> list[dict]:
    """The brief's what-ifs, computed with the engine on fixture lines."""
    from leaguepage.worstball import scoring
    from leaguepage.worstball import stats as st

    def s(values, ent=st.PLAYER):
        return scoring.score_line(st.make_line(ent, "X", values), ruleset, "CHARTED").total

    rb = dict(rush_attempts=18, rush_yards=72)
    qb = dict(pass_attempts=35, pass_completions=22, pass_yards=240, pass_tds=1, pass_interceptions=1,
              sacks_taken=2)
    wr = dict(targets=8, receptions=5, rec_yards=60, drops=0)
    dst = dict(points_allowed=20, net_yards_allowed=330, def_sacks=2, def_interceptions=1)
    rows = [
        ("RB doubles inefficient volume (18-72 -> 36-108)", s(dict(rush_attempts=36, rush_yards=108)) - s(rb)),
        ("RB gains one rushing TD", s(dict(rb, rush_tds=1)) - s(rb)),
        ("QB throws two more interceptions", s(dict(qb, pass_interceptions=3, pass_attempts=37)) - s(qb)),
        ("WR records two more charted drops (two more targets)",
         s(dict(wr, targets=10, drops=2)) - s(wr)),
        ("DST allows another 100 yards", s(dict(dst, net_yards_allowed=430), st.DST) - s(dst, st.DST)),
        ("K misses an easy FG instead of making it", s(dict(fg_missed_0_29=1)) - s(dict(fg_made=1))),
    ]
    return [{"scenario": n, "points": float(d), "share_of_team_week_sd": float(d) / team_week_sd if team_week_sd else None}
            for n, d in rows]


# --- candidates --------------------------------------------------------------

def _q(x: float) -> str:
    return str(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN))


def scaled(base: rules.Ruleset, *, ruleset_id: str, version: str, name: str, scales: dict) -> rules.Ruleset:
    """scales: rule_id -> multiplier (others unchanged). Coefficients rounded to cents; signs preserved."""
    changes = {}
    for r in base.rules:
        if r.id in scales:
            new = Decimal(_q(float(r.coefficient) * scales[r.id]))
            if new == 0 or (new > 0) != (r.coefficient > 0):
                raise ValueError(f"{r.id}: scaling would change its sign or zero it")
            changes[r.id] = str(new)
    return rules.with_coefficients(base, changes, ruleset_id=ruleset_id, version=version, name=name)


def volume_candidate(base):
    """Recon F: move per-opportunity break-evens to roughly the 75th-percentile efficiency week."""
    return rules.with_coefficients(base, {"rush_attempt": "1.05", "target_no_catch": "1.50", "reception": "-0.05",
                                          "rec_yard": "-0.05", "pass_incompletion": "0.85",
                                          "pass_completion": "-0.10"},
                                   ruleset_id="volume", version="0.1.0", name="Volume candidate v0.1")


def disaster_candidate(base):
    """Recon F: turnovers, sacks, drops, misses x1.5; DST points allowed 0.55, baseline -10.50."""
    sc = {k: 1.5 for k in ("pass_int", "sack_taken", "drop", "fumble", "fumble_lost", "fg_miss_0_29",
                           "fg_miss_30_39", "fg_miss_40_49", "fg_miss_50_59", "fg_miss_60_plus", "xp_miss")}
    rs = scaled(base, ruleset_id="disaster", version="0.1.0", name="Disaster candidate v0.1", scales=sc)
    return rules.with_coefficients(rs, {"dst_points_allowed": "0.55", "dst_baseline": "-10.50"},
                                   ruleset_id="disaster", version="0.1.0", name="Disaster candidate v0.1")


def grid_candidates(base) -> list[tuple[dict, rules.Ruleset]]:
    """Structural knobs from the sensitivity ranking, never single-coefficient fiddling."""
    out = []
    for vol, yards, kdst, td, qbs in itertools.product((1.0, 1.15, 1.3), (1.0, 0.85), (1.0, 0.6), (1.0, 0.75),
                                                       (1.0, 0.75)):
        sc: dict = {}
        for r in VOLUME_RULES:
            sc[r] = sc.get(r, 1.0) * vol
        for r in YARD_RULES:
            sc[r] = sc.get(r, 1.0) * yards
        for r in KICK_DST:
            sc[r] = sc.get(r, 1.0) * kdst
        for r in TD_RULES:
            sc[r] = sc.get(r, 1.0) * td
        for r in PASS_RULES:
            sc[r] = sc.get(r, 1.0) * qbs
        knobs = {"volume": vol, "yards": yards, "k_dst": kdst, "td": td, "qb": qbs}
        tag = "-".join(f"{k[0]}{v}" for k, v in knobs.items())
        try:
            rs = scaled(base, ruleset_id="balanced-grid", version=tag, name=f"grid {tag}", scales=sc)
        except ValueError:
            continue
        out.append((knobs, rs))
    return out
