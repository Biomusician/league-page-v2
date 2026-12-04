"""Projection volume x blended efficiency -> a complete per-game stat line.

For each player the blend produces every engine stat (stats.PLAYER_STATS or
DST_STATS) as an expected value per game played:

  volume       pass_attempts, rush_attempts, targets, field-goal and extra-point
               attempts, DST points and yards allowed. From the projection when
               it has them, else the player's history, else the position prior.
  rates        everything else = volume x rate, where
                   rate = w_group x (projected stat / projected volume)
                          + (1 - w_group) x shrunk prior rate
               The projection-implied rate exists only when the projection
               carries both the stat and its volume; otherwise the prior alone.
  prior only   stats projections never carry: drops and the rest of the
               uncaught-target split, field goals by distance, blocked kicks;
               and sacks or lost fumbles when the projection lacks them.

The red team found inefficiency and mistake rates barely persist year to year,
so prior rates arrive already shrunk hard toward the position mean
(history.priors); this module does not shrink them again.

PRIOR CONTRACT. A prior (one player's, or a position's) is a dict, or any
object with the same attributes; anything missing falls through from the
player's prior to the position prior:

  rates         {history.py rate name: shrunk rate}; the names and definitions
                are history.py's (RATE_SPECS below maps each to its stat):
                comp_pct, pass_ypa, pass_td_rate, int_rate, sack_rate (per
                dropback), rush_ypc, rush_td_rate, catch_rate, rec_ypt,
                rec_td_rate, drop_rate (per target), fumble_rate (lost fumbles
                per rush + catch + sack), fg_share_<b>, fg_miss_<b>,
                fg_block_rate, xp_miss_rate, xp_block_rate, dst_<stat>.
  volume        {VOLUMES name: per game played} (history.volume_history).
  games         games of history behind the prior (the thin-history flag).
  availability  shrunk share of team games he plays (history.expected_share).
player_prior() and position_prior() build these from history.py's tables.

Stats with no rate in history and none in the projection (fumbles that were
not lost, two-point conversions, return TDs, DST conversion returns) are 0
unless a projection or prior supplies them; fumbles is never below fumbles_lost.

Weights (config/worstball/draftprep/weights.json, load_weights): the group
shares above, plus an optional "volume" share (default 1.0: volume comes from
the projection whenever it has one, as the design asks; the backtest may try
lower values, which mixes in historical volume).
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from leaguepage.worstball import stats as st
from leaguepage.worstball.draftprep.model import (
    POSITIONS, SRC_BLEND, SRC_HISTORY, SRC_POSITION, SRC_SLEEPER_SEASON, SRC_SLEEPER_WEEK, ProjPlayer,
)
from leaguepage.worstball.draftprep.value import SEASON_GAMES, expected_games

ROOT = Path(__file__).resolve().parents[3]
WEIGHTS_PATH = ROOT / "config" / "worstball" / "draftprep" / "weights.json"

GROUPS = ("efficiency", "touchdowns", "mistakes", "kicking")
DEFAULT_GROUPS = {"efficiency": 0.5, "touchdowns": 0.5, "mistakes": 0.3, "kicking": 0.3, "volume": 1.0,
                  "dst_volume": 1.0}
# Below this many (recency-weighted) games of history a player's rates are mostly the position mean.
THIN_HISTORY_GAMES = 8
# Per-game volume below which a missing rate is not flagged (see blend.rate),
# and below which the projection's own volume is too thin to imply a rate:
# a returner projected for 0.25 lost fumbles on 0.5 touches (return fumbles)
# implied 0.5 lost per touch and topped a 2025 RB board before this rule.
MATERIAL_VOLUME = 1.0

VOLUMES = ("pass_attempts", "rush_attempts", "targets", "fg_attempts", "xp_attempts")
DST_VOLUMES = ("points_allowed", "net_yards_allowed")

# (stat, base volume, weight group, prior rate name). Order matters: sacks
# and receptions come before the lost-fumble rate, whose base includes them.
RATE_SPECS = (
    ("pass_completions", "pass_attempts", "efficiency", "comp_pct"),
    ("pass_yards", "pass_attempts", "efficiency", "pass_ypa"),
    ("pass_tds", "pass_attempts", "touchdowns", "pass_td_rate"),
    ("pass_interceptions", "pass_attempts", "mistakes", "int_rate"),
    ("sacks_taken", "pass_attempts", "mistakes", "sack_rate"),
    ("rush_yards", "rush_attempts", "efficiency", "rush_ypc"),
    ("rush_tds", "rush_attempts", "touchdowns", "rush_td_rate"),
    ("receptions", "targets", "efficiency", "catch_rate"),
    ("rec_yards", "targets", "efficiency", "rec_ypt"),
    ("rec_tds", "targets", "touchdowns", "rec_td_rate"),
    ("fumbles_lost", "touches", "mistakes", "fumble_rate"),
    ("fumbles", "touches", "mistakes", None),
    ("two_pt_conversions", "game", "touchdowns", None),
    ("return_tds", "game", "touchdowns", None),
)
DST_RATE_SPECS = (
    ("def_sacks", "game", "efficiency", "dst_def_sacks"),
    ("def_interceptions", "game", "efficiency", "dst_def_interceptions"),
    ("def_fumble_recoveries", "game", "efficiency", "dst_def_fumble_recoveries"),
    ("def_safeties", "game", "efficiency", "dst_def_safeties"),
    ("def_blocked_kicks", "game", "efficiency", "dst_def_blocked_kicks"),
    ("def_tds", "game", "touchdowns", "dst_def_tds"),
    ("st_tds", "game", "touchdowns", "dst_st_tds"),
    ("def_conversion_returns", "game", "touchdowns", None),
)
# A rate per attempt that cannot exceed 1.
CAPPED_AT_ONE = frozenset({"pass_completions", "receptions", "fg_made", "xp_made"})
FG_BUCKETS = ("0_29", "30_39", "40_49", "50_59", "60_plus")
# nflverse: a blocked kick is neither made nor missed, so attempts = made + missed + blocked
FG_ATTEMPT_PARTS = ("fg_made", "fg_blocked") + tuple(f"fg_missed_{b}" for b in FG_BUCKETS)
XP_ATTEMPT_PARTS = ("xp_made", "xp_missed", "xp_blocked")


class BlendError(ValueError):
    pass


# --- weights ----------------------------------------------------------------------

def load_weights(path: str | Path = WEIGHTS_PATH) -> dict:
    """The weights file, validated: every group share in [0, 1], every SD >= 0."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    for key in ("version", "fitted", "groups", "uncertainty"):
        if key not in data:
            raise BlendError(f"{Path(path).name}: missing {key!r}")
    for g in GROUPS:
        w = data["groups"].get(g)
        if not isinstance(w, (int, float)) or isinstance(w, bool) or not 0.0 <= w <= 1.0:
            raise BlendError(f"{Path(path).name}: group {g!r} share must be a number in [0, 1], got {w!r}")
    for pos in POSITIONS:
        sd = data["uncertainty"].get(pos)
        if not isinstance(sd, (int, float)) or isinstance(sd, bool) or sd < 0:
            raise BlendError(f"{Path(path).name}: uncertainty for {pos} must be a number >= 0, got {sd!r}")
    return data


def group_weights(weights: dict | None) -> dict:
    """Group shares from either the whole weights file or a flat {group: share}
    dict (the backtest's grid passes the flat form); missing groups take defaults."""
    if not weights:
        return dict(DEFAULT_GROUPS)
    flat = weights.get("groups", weights)
    out = dict(DEFAULT_GROUPS)
    out.update({k: float(v) for k, v in flat.items() if isinstance(v, (int, float)) and not isinstance(v, bool)})
    if "dst_volume" not in flat:
        # an older file or a grid that never split DST volume out means "same as volume"
        out["dst_volume"] = out["volume"]
    return out


# --- priors -----------------------------------------------------------------------

def _part(prior, name: str):
    if prior is None:
        return None
    if isinstance(prior, dict):
        return prior.get(name)
    return getattr(prior, name, None)


def _lookup(player_prior, pos_prior, part: str, name: str | None) -> tuple[float | None, str]:
    """(value, SRC_*) from the player's prior, else the position prior."""
    if name is None:
        return None, SRC_POSITION
    for prior, src in ((player_prior, SRC_HISTORY), (pos_prior, SRC_POSITION)):
        d = _part(prior, part) or {}
        if d.get(name) is not None:
            return float(d[name]), src
    return None, SRC_POSITION


def _prior_rate(player_prior, pos_prior, stat: str, name: str | None) -> tuple[float | None, str]:
    """A history rate restated per unit of the blend's base volume."""
    r, src = _lookup(player_prior, pos_prior, "rates", name)
    if r is not None and stat == "sacks_taken":
        # history measures sacks per dropback; the blend's base is pass attempts
        r = r / (1.0 - r) if r < 1.0 else None
    return r, src


def player_prior(key: str, pos: str, table=None, avail=None, volumes: dict | None = None) -> dict | None:
    """One player's prior from history.py's PriorTable, AvailTable and
    volume_history() result. Only rates he has opportunities for are his own;
    the rest fall through to the position prior. None when history has nothing on him."""
    pp = table.players.get(key) if table is not None else None
    if pp is not None and pp.pos != pos:
        pp = None
    pv = (volumes or {}).get(key)
    if pv is not None and pv.pos != pos:
        pv = None
    pa = avail.players.get(key) if avail is not None else None
    if pa is not None and (pa.pos != pos or pa.games_eff <= 0):
        pa = None
    if pp is None and pv is None and pa is None:
        return None
    rates = {} if pp is None else {k: v for k, v in pp.rates.items() if v is not None and pp.opps.get(k, 0.0) > 0}
    return {"rates": rates, "volume": dict(pv.per_game) if pv else {},
            "games": pv.games_eff if pv else None, "availability": pa.share if pa else None}


def position_prior(pos: str, table=None, avail=None, kneels: dict | None = None) -> dict:
    """The position prior: history.py's population means and availability base,
    plus (QB only) history.kneel_rate, which blend() uses to take kneel-downs
    out of a Sleeper QB projection."""
    rates = {k: v for k, v in ((table.pos_mean.get(pos, {}) if table is not None else {}).items()) if v is not None}
    base = avail.base.get(pos) if avail is not None else None
    out = {"rates": rates, "volume": {}, "games": None, "availability": base}
    if pos == "QB" and kneels:
        out["kneels"] = dict(kneels)
    return out


def remove_kneels(proj: ProjPlayer, kneels: dict | None) -> ProjPlayer:
    """A QB projection with its expected kneel-downs taken out.

    Sleeper's QB rush_att and rush_yd track box-score carries, kneels
    included (projected QB carries matched box carries 0.96-1.08 over
    2023-2026, engine carries 1.13-1.31; RBs, who never kneel, matched engine
    carries). The engine's rush_attempts and rush_yards exclude kneels, so
    left in they paid every QB about 0.6 phantom carries a game, and their
    negative yards dragged the projection-implied ypc down. Expected kneels =
    history's kneels per pass attempt x projected pass attempts; their yards
    (negative) are added back. Only Sleeper-sourced carries are touched."""
    if proj.pos != "QB" or not kneels:
        return proj
    pg = proj.per_game
    if "rush_attempts" not in pg or proj.sources.get("rush_attempts") not in (SRC_SLEEPER_WEEK, SRC_SLEEPER_SEASON):
        return proj
    k = min(float(kneels.get("per_pass_attempt") or 0.0) * float(pg.get("pass_attempts", 0.0)),
            float(pg["rush_attempts"]))
    if k <= 0:
        return proj
    new = dict(pg)
    new["rush_attempts"] = float(pg["rush_attempts"]) - k
    if "rush_yards" in new:
        new["rush_yards"] = float(pg["rush_yards"]) - k * float(kneels.get("yards_per_kneel") or 0.0)
    return ProjPlayer(key=proj.key, pos=proj.pos, name=proj.name, team=proj.team, games=proj.games, per_game=new,
                      sources=dict(proj.sources), sleeper_id=proj.sleeper_id, adp=proj.adp, ecr=proj.ecr,
                      flags=list(proj.flags))


def _proj_volume(proj: ProjPlayer, name: str) -> float | None:
    pg = proj.per_game
    if name in pg:
        return float(pg[name])
    # Kick attempts are not engine stats: projections.py maps Sleeper's fga/xpa
    # to them (caught above). Makes + listed misses is only the fallback, since
    # a row that drops a miss bucket (2026: no fgmiss_50p) undercounts it.
    if name == "fg_attempts" and any(p in pg for p in FG_ATTEMPT_PARTS):
        return sum(float(pg.get(p, 0.0)) for p in FG_ATTEMPT_PARTS)
    if name == "xp_attempts" and any(p in pg for p in XP_ATTEMPT_PARTS):
        return sum(float(pg.get(p, 0.0)) for p in XP_ATTEMPT_PARTS)
    return None


def _proj_source(proj: ProjPlayer, stat: str) -> str:
    if stat in proj.sources:
        return proj.sources[stat]
    common = Counter(proj.sources.values()).most_common(1)
    return common[0][0] if common else SRC_SLEEPER_SEASON


# --- the blend --------------------------------------------------------------------

def blend(proj: ProjPlayer, prior_for_player, pos_prior, weights: dict | None, *,
          season_games: int = SEASON_GAMES) -> ProjPlayer:
    """A new ProjPlayer with a complete per-game line, per-stat sources, expected
    games and flags. `proj` carries whatever the projection had (an empty
    per_game means no projection); priors follow the contract in the module doc."""
    w = group_weights(weights)
    proj = remove_kneels(proj, _part(pos_prior, "kneels"))
    pg_out: dict = {}
    src_out: dict = {}
    flags = list(proj.flags)
    has_proj = bool(proj.per_game)
    if not has_proj:
        flags.append("no projection: volume and rates from history")
    prior_games = _part(prior_for_player, "games")
    if prior_for_player is None:
        flags.append("no history: position-mean rates")
    elif prior_games is not None and float(prior_games) < THIN_HISTORY_GAMES:
        flags.append(f"thin history ({float(prior_games):.1f} weighted games): rates mostly position mean")

    vol: dict = {}
    vol_from_proj: dict = {}
    proj_vol: dict = {}       # volume name -> the projection's own volume (None if it has none)
    missing: list = []

    # A defense's points and yards allowed get their own share: a weekly
    # projection prices one opponent, which the backtest found is a worse
    # season guide than the defense's history, while a player's weekly volume
    # (his role) is a better one.
    vshare = w["dst_volume"] if proj.entity() == st.DST else w["volume"]

    def volume(name: str, prior_rate_name: str | None = None) -> None:
        p = _proj_volume(proj, name)
        h, hsrc = _lookup(prior_for_player, pos_prior, "volume", name)
        if h is None and prior_rate_name:
            h, hsrc = _lookup(prior_for_player, pos_prior, "rates", prior_rate_name)
        if p is not None and h is not None and vshare < 1.0:
            vol[name], src = vshare * p + (1 - vshare) * h, SRC_BLEND
        elif p is not None:
            vol[name], src = p, _proj_source(proj, name)
        elif h is not None:
            vol[name], src = h, hsrc
        else:
            vol[name], src = 0.0, SRC_POSITION
        vol_from_proj[name] = p is not None
        proj_vol[name] = p
        if name in st.ALL_STATS[proj.entity()]:
            pg_out[name], src_out[name] = vol[name], src

    def rate(stat: str, base: str, group: str, name: str | None) -> tuple[float, str]:
        prior, psrc = _prior_rate(prior_for_player, pos_prior, stat, name)
        implied = None
        if stat in proj.per_game:
            if base == "game":
                implied = float(proj.per_game[stat])
            elif (proj_vol.get(base) or 0.0) >= MATERIAL_VOLUME:
                # the projection's rate is its stat over ITS OWN volume; dividing by
                # a volume already blended with history would distort the rate
                implied = float(proj.per_game[stat]) / proj_vol[base]
        if implied is None and prior is None:
            # history defines some rates only at their natural position (no
            # passing rates for a WR), so a trick-play sliver of volume is not
            # worth a flag; a real workload with no rate is
            if name is not None and vol.get(base, 1.0) >= MATERIAL_VOLUME:
                missing.append(stat)
            return 0.0, SRC_POSITION
        if implied is None:
            r, src = prior, psrc
        elif prior is None:
            r, src = implied, _proj_source(proj, stat)
        else:
            share = w[group]
            r = share * implied + (1 - share) * prior
            src = SRC_BLEND if 0.0 < share < 1.0 else (_proj_source(proj, stat) if share else psrc)
        if stat in CAPPED_AT_ONE:
            r = min(max(r, 0.0), 1.0)
        return r, src

    if proj.entity() == st.DST:
        for name in DST_VOLUMES:
            volume(name, f"dst_{name}")
        for stat, base, group, name in DST_RATE_SPECS:
            r, src = rate(stat, base, group, name)
            pg_out[stat], src_out[stat] = max(r, 0.0), src
        pg_out["games_played"], src_out["games_played"] = 1.0, SRC_POSITION
    else:
        _blend_player(proj, prior_for_player, pos_prior, volume, rate, vol, vol_from_proj, proj_vol,
                      pg_out, src_out)
        _blend_kicking(proj, prior_for_player, pos_prior, volume, vol, proj_vol, w["kicking"],
                       pg_out, src_out, flags)

    for stat in st.ALL_STATS[proj.entity()]:
        if stat not in pg_out:
            pg_out[stat], src_out[stat] = 0.0, SRC_POSITION
    if missing:
        flags.append("no rate anywhere for " + ", ".join(sorted(set(missing))) + " (counted as 0)")

    proj_games = proj.games if has_proj and proj.games and proj.games > 0 else None
    if proj.pos == "DEF":
        availability = 1.0     # a defense plays every game its team plays
    else:
        availability = _availability(prior_for_player, pos_prior)
    games, how = expected_games(proj_games, availability, season_games)
    # weekly rows never carry season games (by design), so on a week-1 board
    # the fallback is the rule, not news worth a flag on every row
    weekly = has_proj and set(proj.sources.values()) <= {SRC_SLEEPER_WEEK}
    if proj.pos != "DEF" and how != "projection gp x history availability" and not weekly:
        flags.append(f"expected games: {how}")
    return ProjPlayer(key=proj.key, pos=proj.pos, name=proj.name, team=proj.team, games=games,
                      per_game=pg_out, sources=src_out, sleeper_id=proj.sleeper_id, adp=proj.adp,
                      ecr=proj.ecr, flags=flags)


def _availability(player_prior, pos_prior) -> float | None:
    for prior in (player_prior, pos_prior):
        a = _part(prior, "availability")
        if a is not None:
            return min(max(float(a), 0.0), 1.0)
    return None


def _blend_player(proj, player_prior, pos_prior, volume, rate, vol, vol_from_proj, proj_vol,
                  pg_out, src_out) -> None:
    for name in ("pass_attempts", "rush_attempts", "targets"):
        volume(name)
    # Season projections often carry catches but not targets: infer targets
    # from the projected catches and the prior catch rate, so the projection
    # still sets the receiving volume.
    if not vol_from_proj["targets"] and "receptions" in proj.per_game:
        catch, _ = _lookup(player_prior, pos_prior, "rates", "catch_rate")
        if catch and catch > 0:
            vol["targets"] = float(proj.per_game["receptions"]) / min(catch, 1.0)
            vol_from_proj["targets"] = True
            proj_vol["targets"] = vol["targets"]
            pg_out["targets"], src_out["targets"] = vol["targets"], SRC_BLEND

    pg = proj.per_game
    for stat, base, group, name in RATE_SPECS:
        if base == "touches" and "touches" not in vol:
            # history.py's fumble_rate base: rushes + catches + sacks
            vol["touches"] = pg_out["rush_attempts"] + pg_out["receptions"] + pg_out["sacks_taken"]
            vol_from_proj["touches"] = vol["touches"] > 0 and (vol_from_proj["rush_attempts"]
                                                               or vol_from_proj["targets"])
            # the projection's own touches, for its implied fumble rate
            own = sum(float(pg.get(s, 0.0)) for s in ("rush_attempts", "receptions", "sacks_taken"))
            proj_vol["touches"] = own if vol_from_proj["touches"] and own > 0 else None
        r, src = rate(stat, base, group, name)
        x = r * (1.0 if base == "game" else vol[base])
        # yards may be negative; every other expected count is at least 0
        pg_out[stat] = x if stat in st.SIGNED_STATS else max(x, 0.0)
        src_out[stat] = src
    # keep the line internally consistent the way a real line must be
    pg_out["pass_interceptions"] = min(pg_out["pass_interceptions"],
                                       pg_out["pass_attempts"] - pg_out["pass_completions"])
    if pg_out["fumbles"] < pg_out["fumbles_lost"]:
        pg_out["fumbles"], src_out["fumbles"] = pg_out["fumbles_lost"], src_out["fumbles_lost"]

    # Uncaught targets split three ways: drops (history's drop rate per target),
    # then catchable misses if any source rates them, and the rest uncatchable,
    # the same convention stats.make_line uses for a line that leaves them out.
    uncaught = max(pg_out["targets"] - pg_out["receptions"], 0.0)
    d, dsrc = _lookup(player_prior, pos_prior, "rates", "drop_rate")
    drops = min(max(d or 0.0, 0.0) * pg_out["targets"], uncaught)
    c, csrc = _lookup(player_prior, pos_prior, "rates", "catchable_miss_rate")
    misses = min(max(c or 0.0, 0.0) * pg_out["targets"], uncaught - drops)
    pg_out["drops"], src_out["drops"] = drops, dsrc
    pg_out["catchable_misses"], src_out["catchable_misses"] = misses, csrc
    pg_out["uncatchable_targets"], src_out["uncatchable_targets"] = uncaught - drops - misses, SRC_BLEND


def _mix(implied: float | None, prior: float | None, share: float, proj: ProjPlayer, stat: str,
         prior_src: str) -> tuple[float, str]:
    """A make rate: the blend of projection-implied and prior, or whichever exists."""
    if implied is None and prior is None:
        return 0.0, SRC_POSITION
    if implied is None:
        return min(max(prior, 0.0), 1.0), prior_src
    if prior is None:
        return min(max(implied, 0.0), 1.0), _proj_source(proj, stat)
    r = share * implied + (1 - share) * prior
    src = SRC_BLEND if 0.0 < share < 1.0 else (_proj_source(proj, stat) if share else prior_src)
    return min(max(r, 0.0), 1.0), src


def _blend_kicking(proj, player_prior, pos_prior, volume, vol, proj_vol, share, pg_out, src_out,
                   flags) -> None:
    volume("fg_attempts")
    volume("xp_attempts")
    fga, xpa = vol["fg_attempts"], vol["xp_attempts"]

    def prior(name):
        return _lookup(player_prior, pos_prior, "rates", name)

    blk, blk_src = prior("fg_block_rate")
    blk = min(max(blk or 0.0, 0.0), 1.0)
    shares, makes, dist_src = [], [], SRC_POSITION
    for b in FG_BUCKETS:
        s, s_src = prior(f"fg_share_{b}")
        m, _ = prior(f"fg_miss_{b}")
        shares.append(s)
        makes.append(None if m is None else 1.0 - m)
        if s is not None:
            dist_src = s_src
    have_dist = None not in shares and None not in makes and sum(shares) > 0
    if have_dist:
        total = sum(shares)
        shares = [s / total for s in shares]
        prior_make = (1.0 - blk) * sum(s * m for s, m in zip(shares, makes))
    else:
        prior_make = None

    r_fg, fg_src = 0.0, SRC_POSITION
    if fga > 0:
        implied = None
        if (proj_vol.get("fg_attempts") or 0.0) >= MATERIAL_VOLUME and "fg_made" in proj.per_game:
            implied = float(proj.per_game["fg_made"]) / proj_vol["fg_attempts"]
        r_fg, fg_src = _mix(implied, prior_make, share, proj, "fg_made", dist_src)
        if implied is None and prior_make is None:
            flags.append("no field-goal make rate anywhere (counted as 0 made)")
    if not have_dist:
        if fga > 0:
            flags.append("no kick-distance prior: all field goals counted as 30-39 yards")
        shares = [1.0 if b == "30_39" else 0.0 for b in FG_BUCKETS]
        makes = [1.0] * len(FG_BUCKETS)
    # Distance comes from history; the bucket make rates are scaled so the
    # line reproduces the blended overall make rate.
    p0 = (1.0 - blk) * sum(s * m for s, m in zip(shares, makes))
    scale = r_fg / p0 if p0 > 0 else 0.0
    made_total = 0.0
    for b, s, m in zip(FG_BUCKETS, shares, makes):
        att = fga * (1.0 - blk) * s
        made = att * min(m * scale, 1.0)
        pg_out[f"fg_made_{b}"], src_out[f"fg_made_{b}"] = made, fg_src
        pg_out[f"fg_missed_{b}"], src_out[f"fg_missed_{b}"] = att - made, fg_src
        made_total += made
    pg_out["fg_made"], src_out["fg_made"] = made_total, fg_src
    pg_out["fg_blocked"], src_out["fg_blocked"] = fga * blk, blk_src if fga > 0 else SRC_POSITION

    xblk, xblk_src = prior("xp_block_rate")
    xblk = min(max(xblk or 0.0, 0.0), 1.0)
    xmiss, xmiss_src = prior("xp_miss_rate")
    prior_xp = None if xmiss is None else max(1.0 - xmiss - xblk, 0.0)
    r_xp, xp_src = 0.0, SRC_POSITION
    if xpa > 0:
        implied = None
        if (proj_vol.get("xp_attempts") or 0.0) >= MATERIAL_VOLUME and "xp_made" in proj.per_game:
            implied = float(proj.per_game["xp_made"]) / proj_vol["xp_attempts"]
        r_xp, xp_src = _mix(implied, prior_xp, share, proj, "xp_made", xmiss_src)
        if implied is None and prior_xp is None:
            flags.append("no extra-point make rate anywhere (counted as 0 made)")
    r_xp = min(max(r_xp, 0.0), 1.0 - xblk)
    pg_out["xp_made"], src_out["xp_made"] = xpa * r_xp, xp_src
    pg_out["xp_blocked"], src_out["xp_blocked"] = xpa * xblk, xblk_src if xpa > 0 else SRC_POSITION
    pg_out["xp_missed"], src_out["xp_missed"] = xpa * (1.0 - r_xp - xblk), xp_src


def blend_all(players: list[ProjPlayer], priors: dict, pos_priors: dict, weights: dict | None, *,
              season_games: int = SEASON_GAMES) -> list[ProjPlayer]:
    """blend() over a list. priors: player key -> prior; pos_priors: pos -> prior."""
    return [blend(p, priors.get(p.key), pos_priors.get(p.pos), weights, season_games=season_games)
            for p in players]
