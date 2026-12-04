"""nflverse history -> shrunk per-player rate priors, availability, volume and
team environment for the draft-prep board.

Everything here is computed from real regular-season stat lines
(nfl_stats.normalize), reduced to light per-game records and cached. Every
estimate made "as of" a season uses ONLY seasons strictly before it, so a
backtest of the 2025 board never sees a 2025 game.

Why shrink so hard. The red team measured that Worst Ball inefficiency barely
persists year to year: a QB's interception rate or a WR's catch rate last
season says little about next season. So each rate is pulled toward its
position mean with an empirical-Bayes strength k (in opportunities), and k
is never allowed to be smaller than what the observed year-to-year
correlation supports (see eb_strength and k_floor).

RATE DEFINITIONS (numerator / denominator, summed over games; the rate is
only measured on games where every stat it needs is OK and the denominator
is positive):

QB passing
    comp_pct        pass_completions / pass_attempts
    pass_ypa        pass_yards / pass_attempts
    pass_td_rate    pass_tds / pass_attempts
    int_rate        pass_interceptions / pass_attempts
    sack_rate       sacks_taken / (pass_attempts + sacks_taken)   (per dropback)
Rushing (QB RB WR TE)
    rush_ypc        rush_yards / rush_attempts      (kneels already removed upstream)
    rush_td_rate    rush_tds / rush_attempts
Receiving (RB WR TE)
    catch_rate      receptions / targets
    rec_ypt         rec_yards / targets             (per TARGET, not per catch)
    rec_td_rate     rec_tds / targets
    drop_rate       drops / targets                 (charted seasons only; nearly noise)
Ball security (QB RB WR TE)
    fumble_rate     fumbles_lost / (rush_attempts + receptions + sacks_taken)
Kicker. nflverse counts a blocked kick in neither made nor missed
(attempts = made + missed + blocked, checked on 2024), and distance buckets
exist only for made and missed kicks, so:
    fg_share_<b>    (fg_made_<b> + fg_missed_<b>) / sum over buckets of (made + missed)
    fg_miss_<b>     fg_missed_<b> / (fg_made_<b> + fg_missed_<b>)
    fg_block_rate   fg_blocked / (bucketed attempts + fg_blocked)
    xp_miss_rate    xp_missed / (xp_made + xp_missed + xp_blocked)
    xp_block_rate   xp_blocked / (xp_made + xp_missed + xp_blocked)
DST, per game (the denominator is games)
    dst_<stat>      for points_allowed, net_yards_allowed, def_sacks,
                    def_interceptions, def_fumble_recoveries, def_tds,
                    st_tds, def_safeties, def_blocked_kicks
VOLUME per played game (volume_history): pass_attempts, rush_attempts,
targets, fg_attempts (bucketed + blocked), xp_attempts (made + missed + blocked).

Recency. A player's own rate weights the last three seasons before as_of
1, 0.5 and 0.25 (older seasons are dropped); the population mean and k use
every available season before as_of, unweighted.
"""
from __future__ import annotations

import hashlib
import math
import pickle
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from leaguepage.nfl_stats import normalize as nz
from leaguepage.nfl_stats import sources as src
from leaguepage.worstball import calibration as cb
from leaguepage.worstball import eligibility as el
from leaguepage.worstball import stats as st
from leaguepage.worstball.draftprep import model as dm

HISTORY_VERSION = 2          # bump when the record shape or extraction changes (2: kneels)
CACHE_DIR = src.WB_DATA_DIR / "draftprep" / "cache"

RECENCY = (1.0, 0.5, 0.25)   # weights for seasons as_of-1, as_of-2, as_of-3
K_CAP = 1e6                  # "no detectable player signal": the prior wins outright
R_MIN = 0.02                 # year-to-year correlation floor used in k_floor
R_UNKNOWN = 0.25             # assumed persistence when too few season pairs exist
MIN_PAIRS = 20               # season pairs needed before the measured correlation is trusted

FG_BUCKETS = ("0_29", "30_39", "40_49", "50_59", "60_plus")
_FG_BUCKET_STATS = tuple(s for b in FG_BUCKETS for s in (f"fg_made_{b}", f"fg_missed_{b}"))
_XP_ATT = ("xp_made", "xp_missed", "xp_blocked")
DST_RATE_STATS = ("points_allowed", "net_yards_allowed", "def_sacks", "def_interceptions",
                  "def_fumble_recoveries", "def_tds", "st_tds", "def_safeties", "def_blocked_kicks")

# Per-game volume a projection supplies (or volume_history fills in).
VOLUME = {
    "pass_attempts": ("pass_attempts",),
    "rush_attempts": ("rush_attempts",),
    "targets": ("targets",),
    "fg_attempts": _FG_BUCKET_STATS + ("fg_blocked",),
    "xp_attempts": _XP_ATT,
}

# Usage pools that define a "regular" for the availability base rate; same
# sizes as the vacancy usage pool, plus one kicker per team.
REGULAR_POOL = {"QB": 32, "RB": 48, "WR": 72, "TE": 36, "K": 32}
_USAGE = {"QB": ("pass_attempts", "sacks_taken", "rush_attempts"), "RB": ("rush_attempts", "targets"),
          "WR": ("targets",), "TE": ("targets",), "K": _FG_BUCKET_STATS + ("fg_blocked",) + _XP_ATT}
MIN_REGULAR_GAMES = 4


@dataclass
class HistRec:
    season: int
    week: int
    key: str            # GSIS id, or team abbreviation for a DST
    pos: str            # model.POSITIONS
    team: str
    opp: str
    name: str
    stats: dict         # engine stat -> int, OK values only
    played: bool        # eligibility.had_opportunity (always True for a DST)
    # (count, yards) of his kneel-downs: not an engine stat (the engine's
    # rush_attempts and rush_yards exclude them), kept because Sleeper's QB
    # projections include them and the blend must take them back out
    kneels: tuple = (0, 0)


@dataclass(frozen=True)
class RateDef:
    name: str
    num: tuple          # stats summed into the numerator
    den: tuple          # stats summed into the denominator; () means per game
    positions: tuple
    min_n: float        # denominator a season needs to enter the year-to-year correlation


_PASS = ("QB",)
_RUSH = ("QB", "RB", "WR", "TE")
_REC = ("RB", "WR", "TE")
RATES: tuple = (
    RateDef("comp_pct", ("pass_completions",), ("pass_attempts",), _PASS, 150),
    RateDef("pass_ypa", ("pass_yards",), ("pass_attempts",), _PASS, 150),
    RateDef("pass_td_rate", ("pass_tds",), ("pass_attempts",), _PASS, 150),
    RateDef("int_rate", ("pass_interceptions",), ("pass_attempts",), _PASS, 150),
    RateDef("sack_rate", ("sacks_taken",), ("pass_attempts", "sacks_taken"), _PASS, 150),
    RateDef("rush_ypc", ("rush_yards",), ("rush_attempts",), _RUSH, 40),
    RateDef("rush_td_rate", ("rush_tds",), ("rush_attempts",), _RUSH, 40),
    RateDef("catch_rate", ("receptions",), ("targets",), _REC, 30),
    RateDef("rec_ypt", ("rec_yards",), ("targets",), _REC, 30),
    RateDef("rec_td_rate", ("rec_tds",), ("targets",), _REC, 30),
    RateDef("drop_rate", ("drops",), ("targets",), _REC, 30),
    RateDef("fumble_rate", ("fumbles_lost",), ("rush_attempts", "receptions", "sacks_taken"), _RUSH, 60),
) + tuple(
    RateDef(f"fg_share_{b}", (f"fg_made_{b}", f"fg_missed_{b}"), _FG_BUCKET_STATS, ("K",), 15)
    for b in FG_BUCKETS
) + tuple(
    RateDef(f"fg_miss_{b}", (f"fg_missed_{b}",), (f"fg_made_{b}", f"fg_missed_{b}"), ("K",), 5)
    for b in FG_BUCKETS
) + (
    RateDef("fg_block_rate", ("fg_blocked",), _FG_BUCKET_STATS + ("fg_blocked",), ("K",), 15),
    RateDef("xp_miss_rate", ("xp_missed",), _XP_ATT, ("K",), 15),
    RateDef("xp_block_rate", ("xp_blocked",), _XP_ATT, ("K",), 15),
) + tuple(RateDef(f"dst_{s}", (s,), (), ("DEF",), 8) for s in DST_RATE_STATS)
RATE_BY_NAME = {r.name: r for r in RATES}


def rates_for(pos: str) -> list[RateDef]:
    return [r for r in RATES if pos in r.positions]


# --- loading -------------------------------------------------------------------

def _record(line: st.StatLine) -> HistRec | None:
    pos = "DEF" if line.entity_type == st.DST else cb.POS_MAP.get(line.position, line.position)
    if pos not in dm.POSITIONS:
        return None
    stats = {}
    for name in st.ALL_STATS[line.entity_type]:
        v, s = st.stat_value(line, name)
        if s == st.OK:
            stats[name] = v
    played = True if pos == "DEF" else el.had_opportunity(line)
    kn = (line.source or {}).get("kneels") or (0, 0)
    return HistRec(line.season, line.week, line.entity_id, pos, line.team, line.opponent, line.name, stats, played,
                   (int(kn[0] or 0), float(kn[1] or 0)))


def build_history(seasons: list[int]) -> list[HistRec]:
    """Uncached extraction from the local nflverse cache (no network)."""
    out = []
    schedule = nz.load_schedule()
    for season in seasons:
        sd = nz.load_season(season, charted=True, schedule=schedule)
        weeks = sorted({int(r["week"]) for r in sd.schedule.values()
                        if r["game_type"] == "REG" and r["home_score"] not in ("", "NA")})
        for w in weeks:
            for line in nz.week_player_lines(sd, w) + nz.week_dst_lines(sd, w):
                rec = _record(line)
                if rec is not None:
                    out.append(rec)
    return out


def cache_key(seasons: list[int], cache_dir: Path = src.CACHE_DIR) -> dict:
    manifest = cache_dir / "manifest.json"
    return {"version": HISTORY_VERSION, "seasons": sorted(seasons),
            "manifest": hashlib.sha256(manifest.read_bytes()).hexdigest() if manifest.exists() else None}


def load_history(seasons: list[int], refresh: bool = False, cache_dir: Path = CACHE_DIR) -> list[HistRec]:
    """Per-game records for `seasons`, from a pickle rebuilt whenever the
    seasons, the record version or the nflverse manifest change."""
    key = cache_key(seasons)
    tag = "-".join(str(s) for s in key["seasons"])
    path = Path(cache_dir) / f"history_{tag}_{(key['manifest'] or 'none')[:12]}.pkl"
    if path.exists() and not refresh:
        with open(path, "rb") as fh:
            stored = pickle.load(fh)
        if isinstance(stored, dict) and stored.get("key") == key:
            return stored["recs"]
    recs = build_history(key["seasons"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        pickle.dump({"key": key, "recs": recs}, fh)
    return recs


# --- shrinkage machinery ---------------------------------------------------------

def before(history: list[HistRec], as_of_season: int) -> list[HistRec]:
    """The only records an as-of-season estimate may see."""
    return [r for r in history if r.season < as_of_season]


def recency_weight(season: int, as_of_season: int) -> float:
    lag = as_of_season - season
    return RECENCY[lag - 1] if 1 <= lag <= len(RECENCY) else 0.0


def game_part(rec: HistRec, rate: RateDef) -> tuple[float, float] | None:
    """(numerator, denominator) one game contributes, or None when a needed
    stat is not OK or there was no opportunity."""
    need = rate.num + rate.den
    if any(s not in rec.stats for s in need):
        return None
    den = float(sum(rec.stats[s] for s in rate.den)) if rate.den else 1.0
    if den <= 0:
        return None
    return float(sum(rec.stats[s] for s in rate.num)), den


def eb_strength(units: list[list[tuple[float, float]]]) -> dict:
    """Method-of-moments empirical Bayes for a ratio estimated from several
    units (player-seasons), each a list of per-game (numerator, denominator).

    Model: unit i's observed rate r_i = true rate + noise with variance
    sigma2 / n_i, true rates spread with variance tau2 around the mean m.
      m      = sum(num) / sum(den)                              (opportunity-weighted)
      sigma2 = sum_i sum_g n_g (r_g - r_i)^2 / sum_i (G_i - 1)  (per-opportunity noise,
               measured game to game inside each unit, so it works for yards
               as well as binomial rates)
      tau2   = (sum_i n_i (r_i - m)^2 - (P - 1) sigma2) / (N - sum_i n_i^2 / N)
      k      = sigma2 / tau2   (opportunities of prior weight; inf when tau2 <= 0)
    Shrunk rate = (num + k m) / (n + k); reliability n / (n + k)."""
    tot = []
    within_ss, within_df = 0.0, 0
    for games in units:
        g = [(a, b) for a, b in games if b > 0]
        n = sum(b for _, b in g)
        if n <= 0:
            continue
        r_i = sum(a for a, _ in g) / n
        tot.append((r_i, n))
        within_ss += sum(b * (a / b - r_i) ** 2 for a, b in g)
        within_df += len(g) - 1
    big_n = sum(n for _, n in tot)
    if big_n <= 0:
        return {"mean": None, "sigma2": None, "tau2": None, "k_mom": K_CAP, "units": 0, "opps": 0.0}
    m = sum(r * n for r, n in tot) / big_n
    sigma2 = within_ss / within_df if within_df > 0 else None
    c = big_n - sum(n * n for _, n in tot) / big_n
    tau2 = None
    k = K_CAP
    if sigma2 is not None and c > 0 and len(tot) > 1:
        tau2 = (sum(n * (r - m) ** 2 for r, n in tot) - (len(tot) - 1) * sigma2) / c
        if tau2 > 0:
            k = min(sigma2 / tau2, K_CAP)
    return {"mean": m, "sigma2": sigma2, "tau2": tau2, "k_mom": k, "units": len(tot), "opps": big_n}


def k_floor(n_typ: float, r_yy: float) -> float:
    """Smallest k allowed: a typical season of n_typ opportunities must not get
    more reliability n/(n+k) than the year-to-year correlation r_yy supports,
    i.e. k >= n_typ (1 - r) / r. Persistence measured this way includes real
    change between seasons, which is exactly what a preseason board faces."""
    r = min(max(r_yy, R_MIN), 0.99) if r_yy == r_yy else R_UNKNOWN
    return n_typ * (1.0 - r) / r


def shrink(num: float, den: float, mean: float | None, k: float) -> float | None:
    if mean is None:
        return None
    if den + k <= 0:
        return mean
    return (num + k * mean) / (den + k)


def _pearson(a: list, b: list) -> float:
    if len(a) < 3:
        return float("nan")
    ma, mb = statistics.fmean(a), statistics.fmean(b)
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va == 0 or vb == 0:
        return float("nan")
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def _year_to_year(seasons_of: dict, min_n: float) -> tuple[float, int, float | None]:
    """seasons_of: (key, season) -> (num, den). Correlation of a unit's rate
    with the same key's next-season rate, both seasons with den >= min_n.
    Returns (r, pairs, median first-season den)."""
    a, b, ns = [], [], []
    for (key, s), (num, den) in seasons_of.items():
        nxt = seasons_of.get((key, s + 1))
        if den >= min_n and nxt and nxt[1] >= min_n:
            a.append(num / den)
            b.append(nxt[0] / nxt[1])
            ns.append(den)
    r = _pearson(a, b) if len(a) >= MIN_PAIRS else float("nan")
    return r, len(a), (statistics.median(ns) if ns else None)


def _estimate(units_by_key: dict, min_n: float) -> dict:
    """units_by_key: (key, season) -> [per-game (num, den)]. MoM k, floored."""
    est = eb_strength(list(units_by_key.values()))
    totals = {ks: (sum(a for a, _ in g), sum(b for _, b in g)) for ks, g in units_by_key.items()}
    totals = {ks: t for ks, t in totals.items() if t[1] > 0}
    r, pairs, n_typ = _year_to_year(totals, min_n)
    if n_typ is None:
        dens = [d for _, d in totals.values()]
        n_typ = statistics.median(dens) if dens else 0.0
    floor = k_floor(n_typ, r)
    k = min(max(est["k_mom"], floor), K_CAP)
    return {**est, "r_yy": None if r != r else r, "pairs": pairs, "n_typ": n_typ, "k_floor": floor, "k": k}


# --- priors ----------------------------------------------------------------------

@dataclass
class PlayerPrior:
    key: str
    pos: str
    name: str
    team: str
    rates: dict = field(default_factory=dict)   # rate -> shrunk value (None if the position has no data)
    opps: dict = field(default_factory=dict)    # rate -> recency-weighted opportunities (effective n)
    raw: dict = field(default_factory=dict)     # rate -> recency-weighted raw rate (None without opportunity)


@dataclass
class PriorTable:
    as_of: int
    seasons: list                 # seasons the table was built from (all < as_of)
    pos_mean: dict                # pos -> rate -> opportunity-weighted population mean (None if no data)
    k: dict                       # pos -> rate -> shrinkage strength in opportunities
    detail: dict                  # pos -> rate -> eb_strength/_estimate diagnostics
    players: dict                 # key -> PlayerPrior


def _latest(recs: list[HistRec]) -> dict:
    """key -> its most recent record (position, name and team come from it)."""
    out = {}
    for r in sorted(recs, key=lambda r: (r.season, r.week)):
        out[r.key] = r
    return out


def priors(history: list[HistRec], as_of_season: int) -> PriorTable:
    recs = before(history, as_of_season)
    latest = _latest(recs)
    # (pos, rate) -> (key, season) -> per-game parts; a record counts at the position it was charted at
    units: dict = defaultdict(lambda: defaultdict(list))
    for r in recs:
        for rate in rates_for(r.pos):
            part = game_part(r, rate)
            if part is not None:
                units[(r.pos, rate.name)][(r.key, r.season)].append(part)
    pos_mean: dict = defaultdict(dict)
    ks: dict = defaultdict(dict)
    detail: dict = defaultdict(dict)
    for pos in dm.POSITIONS:
        for rate in rates_for(pos):
            est = _estimate(units.get((pos, rate.name), {}), rate.min_n)
            pos_mean[pos][rate.name] = est["mean"]
            ks[pos][rate.name] = est["k"]
            detail[pos][rate.name] = est
    # (key, pos, rate) -> recency-weighted [num, den]
    own: dict = defaultdict(lambda: [0.0, 0.0])
    for (pos, rate_name), by_unit in units.items():
        for (key, season), parts in by_unit.items():
            w = recency_weight(season, as_of_season)
            if w > 0:
                acc = own[(key, pos, rate_name)]
                acc[0] += w * sum(a for a, _ in parts)
                acc[1] += w * sum(b for _, b in parts)
    players = {}
    for key, last in latest.items():
        pp = PlayerPrior(key, last.pos, last.name, last.team)
        for rate in rates_for(last.pos):
            num, den = own.get((key, last.pos, rate.name), (0.0, 0.0))
            pp.opps[rate.name] = den
            pp.raw[rate.name] = num / den if den > 0 else None
            pp.rates[rate.name] = shrink(num, den, pos_mean[last.pos][rate.name], ks[last.pos][rate.name])
        players[key] = pp
    return PriorTable(as_of_season, sorted({r.season for r in recs}), dict(pos_mean), dict(ks), dict(detail),
                      players)


def player_rate(table: PriorTable, key: str, pos: str, rate: str) -> tuple[float | None, float, str]:
    """(value, effective opportunities, model.SRC_*). A rookie, a player with
    no history at this position, or one with no opportunity gets the position mean."""
    pp = table.players.get(key)
    if pp is not None and pp.pos == pos and pp.opps.get(rate, 0.0) > 0:
        return pp.rates[rate], pp.opps[rate], dm.SRC_HISTORY
    return table.pos_mean.get(pos, {}).get(rate), 0.0, dm.SRC_POSITION


# --- availability ----------------------------------------------------------------

def team_games(recs: list[HistRec]) -> dict:
    """(season, team) -> completed regular-season games, counted from DST lines."""
    out: dict = defaultdict(int)
    for r in recs:
        if r.pos == "DEF":
            out[(r.season, r.key)] += 1
    return dict(out)


def _player_seasons(recs: list[HistRec]) -> dict:
    """(key, season) -> {"pos", "team", "played", "usage"} for non-DST players."""
    by: dict = defaultdict(list)
    for r in recs:
        if r.pos != "DEF":
            by[(r.key, r.season)].append(r)
    out = {}
    for ks, rs in by.items():
        rs.sort(key=lambda r: r.week)
        teams: dict = defaultdict(int)
        for r in rs:
            teams[r.team] += 1
        pos = rs[-1].pos
        played = [r for r in rs if r.played]
        usage = sum(sum(r.stats.get(s, 0) for s in _USAGE.get(pos, ())) for r in played)
        out[ks] = {"pos": pos, "team": max(teams, key=lambda t: (teams[t], t)), "played": len(played),
                   "usage_pg": usage / len(played) if played else 0.0}
    return out


def _season_games(tg: dict, season: int, team: str, played: int) -> int:
    # a player traded mid-season can out-play his final team's count; never let share exceed 1
    n = tg.get((season, team)) or max((v for (s, _), v in tg.items() if s == season), default=17)
    return max(n, played)


def _regulars(ps: dict) -> set:
    """(key, season) in the position's usage pool by per-game volume, among
    player-seasons with at least MIN_REGULAR_GAMES played."""
    by: dict = defaultdict(list)
    for (key, season), v in ps.items():
        if v["pos"] in REGULAR_POOL and v["played"] >= MIN_REGULAR_GAMES:
            by[(season, v["pos"])].append((key, season, v["usage_pg"]))
    out = set()
    for (season, pos), rows in by.items():
        rows.sort(key=lambda x: (-x[2], x[0]))
        out.update((k, s) for k, s, _ in rows[:REGULAR_POOL[pos]])
    return out


@dataclass
class PlayerAvail:
    key: str
    pos: str
    share: float        # expected share of team games with an opportunity
    games_eff: float    # recency-weighted team games observed
    played_eff: float   # recency-weighted games played
    raw: float | None


@dataclass
class AvailTable:
    as_of: int
    base: dict          # pos -> base share for a player who was a regular the season before
    k: dict             # pos -> prior strength in team games
    detail: dict
    players: dict       # key -> PlayerAvail


DEFAULT_BASE = 0.8      # only when no season pair exists at all (tests, first season)


def availability(history: list[HistRec], as_of_season: int) -> AvailTable:
    """Expected share of team games a player has an opportunity in.

    Base rate (per position): among players who were regulars in season s
    (usage pool by per-game volume, >= 4 games), the pooled share of team
    games they played in s+1 (both seasons before as_of). That is the
    question a draft asks. A player with no record at all in s+1 is left out,
    because retirement and a season-ending injury look the same here; this
    makes the base slightly optimistic for injury.

    Shrinkage: beta-binomial method of moments on those next-season shares,
    k = m(1-m)/tau2 - 1, floored by the year-to-year correlation of share.
    "Played" means had_opportunity, so a backup's bench weeks count against
    him: in Worst Ball a game without opportunity costs the slot all the same.
    DST always plays: share 1."""
    recs = before(history, as_of_season)
    tg = team_games(recs)
    ps = _player_seasons(recs)
    regs = _regulars(ps)
    pairs: dict = defaultdict(list)
    for (key, season) in regs:
        nxt = ps.get((key, season + 1))
        if nxt is None or nxt["pos"] != ps[(key, season)]["pos"]:
            continue
        g0 = _season_games(tg, season, ps[(key, season)]["team"], ps[(key, season)]["played"])
        g1 = _season_games(tg, season + 1, nxt["team"], nxt["played"])
        pairs[nxt["pos"]].append((ps[(key, season)]["played"] / g0, nxt["played"], g1))
    base, ks, detail = {"DEF": 1.0}, {"DEF": K_CAP}, {}
    for pos in REGULAR_POOL:
        rows = pairs.get(pos, [])
        played = sum(p for _, p, _ in rows)
        games = sum(g for _, _, g in rows)
        m = played / games if games > 0 else DEFAULT_BASE
        k = K_CAP
        tau2 = None
        if len(rows) > 1 and 0 < m < 1:
            shares = [(p / g, g) for _, p, g in rows]
            var_w = sum(g * (s - m) ** 2 for s, g in shares) / games
            tau2 = var_w - m * (1 - m) * len(rows) / games
            if tau2 > 0:
                k = max(m * (1 - m) / tau2 - 1.0, 1.0)
        r = _pearson([a for a, _, _ in rows], [p / g for _, p, g in rows]) if len(rows) >= MIN_PAIRS else float("nan")
        n_typ = statistics.median([g for _, _, g in rows]) if rows else 17.0
        floor = k_floor(n_typ, r)
        base[pos] = m
        ks[pos] = min(max(k, floor), K_CAP)
        detail[pos] = {"pairs": len(rows), "tau2": tau2, "k_mom": k, "r_yy": None if r != r else r,
                       "k_floor": floor, "n_typ": n_typ}
    own: dict = defaultdict(lambda: [0.0, 0.0])
    for (key, season), v in ps.items():
        w = recency_weight(season, as_of_season)
        if w > 0:
            own[key][0] += w * v["played"]
            own[key][1] += w * _season_games(tg, season, v["team"], v["played"])
    players = {}
    latest = _latest([r for r in recs if r.pos != "DEF"])
    for key, last in latest.items():
        pos = last.pos
        played_w, games_w = own.get(key, (0.0, 0.0))
        b = base.get(pos, DEFAULT_BASE)
        share = shrink(played_w, games_w, b, ks.get(pos, K_CAP))
        players[key] = PlayerAvail(key, pos, share, games_w, played_w, played_w / games_w if games_w > 0 else None)
    for (season, team), n in tg.items():
        w = recency_weight(season, as_of_season)
        pa = players.setdefault(team, PlayerAvail(team, "DEF", 1.0, 0.0, 0.0, 1.0))
        pa.games_eff += w * n
        pa.played_eff += w * n
    return AvailTable(as_of_season, base, ks, detail, players)


def expected_share(table: AvailTable, key: str, pos: str) -> tuple[float, str]:
    """(share of team games, model.SRC_*); rookies and unknowns get the position base."""
    pa = table.players.get(key)
    if pa is not None and pa.pos == pos and pa.games_eff > 0:
        return pa.share, dm.SRC_HISTORY
    return table.base.get(pos, DEFAULT_BASE), dm.SRC_POSITION


# --- volume ----------------------------------------------------------------------

@dataclass
class PlayerVolume:
    key: str
    pos: str
    name: str
    team: str
    games_eff: float                               # recency-weighted played games
    per_game: dict = field(default_factory=dict)   # VOLUME name -> recency-weighted per played game


def volume_history(history: list[HistRec], as_of_season: int) -> dict:
    """key -> PlayerVolume over played games in the last three seasons before
    as_of. Unshrunk on purpose: volume is role, which a projection (or the
    Commissioner) knows better than a population mean; this is only the
    fallback for players Sleeper does not project. A stat not OK in a game
    drops that game from that stat's average only."""
    recs = [r for r in before(history, as_of_season)
            if r.pos != "DEF" and r.played and recency_weight(r.season, as_of_season) > 0]
    latest = _latest(recs)
    acc: dict = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))
    games: dict = defaultdict(float)
    for r in recs:
        w = recency_weight(r.season, as_of_season)
        games[r.key] += w
        for name, parts in VOLUME.items():
            if all(s in r.stats for s in parts):
                a = acc[r.key][name]
                a[0] += w * sum(r.stats[s] for s in parts)
                a[1] += w
    out = {}
    for key, last in latest.items():
        pg = {name: (v[0] / v[1] if v[1] > 0 else 0.0) for name, v in acc[key].items()}
        for name in VOLUME:
            pg.setdefault(name, 0.0)
        out[key] = PlayerVolume(key, last.pos, last.name, last.team, games[key], pg)
    return out


# --- kneel-downs -----------------------------------------------------------------

# A QB game counts toward the kneel rate only when he was the passer, so a
# backup's mop-up snaps do not dilute it.
KNEEL_MIN_PASS_ATT = 15


def kneel_rate(history: list[HistRec], as_of_season: int) -> dict:
    """Position-mean QB kneel-downs per pass attempt and yards per kneel,
    over QB games with at least KNEEL_MIN_PASS_ATT attempts before as_of.

    A position mean, not a per-QB rate: kneels follow the game script (the
    team is winning), and a QB's own kneel rate barely tracks his projection
    error (per-QB correlation 0.04 to 0.25 over 2023-2026). Per pass attempt so
    a backup's sliver of projected volume loses a sliver of kneels."""
    att = kneels = 0
    yards = 0.0
    games = 0
    for r in before(history, as_of_season):
        if r.pos != "QB" or r.stats.get("pass_attempts", 0) < KNEEL_MIN_PASS_ATT:
            continue
        games += 1
        att += r.stats["pass_attempts"]
        kneels += r.kneels[0]
        yards += r.kneels[1]
    return {"per_pass_attempt": kneels / att if att else 0.0,
            "yards_per_kneel": yards / kneels if kneels else 0.0,
            "per_game": kneels / games if games else 0.0, "games": games}


# --- the backtest pool -------------------------------------------------------------

def regulars(history: list[HistRec], season: int) -> dict:
    """key -> his latest record, for every player in `season`'s usage pool
    (REGULAR_POOL by per-game volume, >= MIN_REGULAR_GAMES played): the
    players a drafter the next summer would expect to see on a board."""
    recs = [r for r in history if r.season == season and r.pos != "DEF"]
    latest = _latest(recs)
    return {k: latest[k] for k, _ in _regulars(_player_seasons(recs)) if k in latest}


def charted_positions(history: list[HistRec], as_of_season: int) -> dict:
    """key -> the position he was last charted at before as_of (non-DST)."""
    return {k: r.pos for k, r in _latest([r for r in before(history, as_of_season) if r.pos != "DEF"]).items()}


# --- team environment ------------------------------------------------------------

@dataclass
class TeamEnv:
    as_of: int
    league: dict        # "points_pg" / "yards_pg" -> league mean per team-game
    k: dict             # same keys -> shrinkage strength in games
    detail: dict
    teams: dict         # team -> {"points_pg", "yards_pg", "games_eff"}


_ENV = {"points_pg": "points_allowed", "yards_pg": "net_yards_allowed"}


def team_environment(history: list[HistRec], as_of_season: int) -> TeamEnv:
    """Each offense's points and net yards per game, read off its opponents'
    DST lines (so points are the ones a DST is charged for: defensive and
    return scores against them are already excluded), shrunk toward the
    league mean with a floored method-of-moments k and recency-weighted.
    For the DST opponent adjustment: opponents come from the schedule."""
    recs = [r for r in before(history, as_of_season) if r.pos == "DEF"]
    units: dict = {name: defaultdict(list) for name in _ENV}
    for r in recs:
        for name, stat in _ENV.items():
            if stat in r.stats:
                units[name][(r.opp, r.season)].append((float(r.stats[stat]), 1.0))
    league, ks, detail = {}, {}, {}
    for name in _ENV:
        est = _estimate(units[name], 8)
        league[name], ks[name], detail[name] = est["mean"], est["k"], est
    teams = {}
    for team in sorted({t for u in units.values() for t, _ in u}):
        row = {}
        g_eff = 0.0
        for name in _ENV:
            num = den = 0.0
            for (t, season), parts in units[name].items():
                if t != team:
                    continue
                w = recency_weight(season, as_of_season)
                num += w * sum(a for a, _ in parts)
                den += w * len(parts)
            row[name] = shrink(num, den, league[name], ks[name])
            g_eff = max(g_eff, den)
        row["games_eff"] = g_eff
        teams[team] = row
    return TeamEnv(as_of_season, league, ks, detail, teams)
