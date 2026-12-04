"""Expert projections -> ProjPlayer: per-game expected stats in engine stat names.

Source: Sleeper's projections endpoint (Rotowire numbers), read from a
sources.py snapshot. Two row shapes:

  season rows  stats are SEASON TOTALS plus gp (which counts weeks: 18 for a
               full-time starter); divided by min(gp, season games) to per game,
               games = gp capped at the season's game count. A past season's
               season rows were revised through that season, so they are
               never a preseason record (backtests use week-1 rows instead).
  weekly rows  stats are already one game's expectation; `games` is left 0
               for the caller (the backtest supplies availability itself).

Sleeper key -> engine stat (every mapping this module makes; summed keys are
added before any division):

  player                          engine
  pass_att                        pass_attempts
  pass_cmp                        pass_completions
  pass_yd                         pass_yards
  pass_int                        pass_interceptions
  pass_sack                       sacks_taken
  pass_td                         pass_tds
  rush_att / rush_yd / rush_td    rush_attempts / rush_yards / rush_tds
  rec_tgt                         targets
  rec / rec_yd / rec_td           receptions / rec_yards / rec_tds
  fum                             fumbles
  fum_lost                        fumbles_lost
  pass_2pt + rush_2pt + rec_2pt   two_pt_conversions
  pr_td + kr_td + def_kr_td + def_pr_td   return_tds   (on a player row the
                                  def_kr_*/def_pr_* keys are his own returns)
  kicker
  fgm                             fg_made
  fgm_0_19 + fgm_20_29            fg_made_0_29
  fgm_30_39 / fgm_40_49           fg_made_30_39 / fg_made_40_49
  fgm_50_59 / fgm_60p             fg_made_50_59 / fg_made_60_plus
  fgm_50p (when no 50-59/60+ split)   fg_made_50_59  (Rotowire projects 50+
                                  as one bucket; 60+ makes are rare enough
                                  that putting all of it at 50-59 is the
                                  smaller error)
  fgmiss_0_19 + fgmiss_20_29      fg_missed_0_29
  fgmiss_30_39 / fgmiss_40_49     fg_missed_30_39 / fg_missed_40_49
  fgmiss_50_59 / fgmiss_60p       fg_missed_50_59 / fg_missed_60_plus
  fgmiss_50p (when no split)      fg_missed_50_59  (same reasoning)
  xpm / xpmiss                    xp_made / xp_missed
  fga / xpa                       fg_attempts / xp_attempts   (NOT engine stats:
                                  the blend's kick volume. Rebuilding
                                  attempts from makes + listed misses
                                  undercounts whenever a row drops a miss
                                  bucket -- 2026 rows carry no fgmiss_50p
                                  while fgm still counts 50+ makes, which
                                  cut attempts 11% and pushed the implied
                                  make rate from .85 to .95)
  DST
  pts_allow                       points_allowed
  yds_allow                       net_yards_allowed
  sack                            def_sacks
  int                             def_interceptions
  fum_rec                         def_fumble_recoveries
  safe                            def_safeties
  blk_kick                        def_blocked_kicks
  def_td                          def_tds   (already includes pass_int_td and
                                  def_fum_td, which are its parts: not added)
  st_td, else def_kr_td + def_pr_td   st_tds
  def_2pt                         def_conversion_returns
  (always 1 per game)             games_played

QB rush_att / rush_yd include kneel-downs, which the engine's rush_attempts
and rush_yards exclude. They are mapped as they come; blend.remove_kneels
takes the expected kneels back out using history's kneel rate.

Deliberately not mapped: pass_inc (the engine derives incompletions),
every pts_* (Sleeper's own
fantasy points, never an input), adp_* other than adp_half_ppr, cmp_pct,
pos_adp_*, *_fd, *_40p, rec_0_4.. buckets, bonus_*, ff, tkl_loss,
pts_allow_*/yds_allow_* bucket indicators, pr/pr_yd/def_kr_yd/def_pr_yd
return volume, fgm_yds, and on player rows def_fum_td and pass_int_td (no
engine stat; on a DST row they are already inside def_td). unmapped_keys()
lists whatever else a new snapshot carries. Stats Sleeper does not project
(drops, uncatchable_targets, catchable_misses, fg_blocked, xp_blocked, ...)
are simply absent: blend.py fills them from history.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from leaguepage.names import normalize_name
from leaguepage.nfl_stats import identity as idn
from leaguepage.nfl_stats import sources as nsrc
from leaguepage.worstball.draftprep.model import (POSITIONS, SRC_SLEEPER_SEASON, SRC_SLEEPER_WEEK,
                                                  ProjPlayer)

REPO = Path(__file__).resolve().parents[3]
ECR_PATH = REPO / "refdata" / "adp" / "fantasypros_ecr_redraft_half_ppr.json"

# engine stat -> Sleeper keys summed into it
PLAYER_MAP = {
    "pass_attempts": ("pass_att",),
    "pass_completions": ("pass_cmp",),
    "pass_yards": ("pass_yd",),
    "pass_interceptions": ("pass_int",),
    "sacks_taken": ("pass_sack",),
    "pass_tds": ("pass_td",),
    "rush_attempts": ("rush_att",),
    "rush_yards": ("rush_yd",),
    "rush_tds": ("rush_td",),
    "targets": ("rec_tgt",),
    "receptions": ("rec",),
    "rec_yards": ("rec_yd",),
    "rec_tds": ("rec_td",),
    "fumbles": ("fum",),
    "fumbles_lost": ("fum_lost",),
    "two_pt_conversions": ("pass_2pt", "rush_2pt", "rec_2pt"),
    "return_tds": ("pr_td", "kr_td", "def_kr_td", "def_pr_td"),
}
KICKER_MAP = {
    "fg_made": ("fgm",),
    "fg_made_0_29": ("fgm_0_19", "fgm_20_29"),
    "fg_made_30_39": ("fgm_30_39",),
    "fg_made_40_49": ("fgm_40_49",),
    "fg_made_50_59": ("fgm_50_59",),
    "fg_made_60_plus": ("fgm_60p",),
    "fg_missed_0_29": ("fgmiss_0_19", "fgmiss_20_29"),
    "fg_missed_30_39": ("fgmiss_30_39",),
    "fg_missed_40_49": ("fgmiss_40_49",),
    "fg_missed_50_59": ("fgmiss_50_59",),
    "fg_missed_60_plus": ("fgmiss_60p",),
    "xp_made": ("xpm",),
    "xp_missed": ("xpmiss",),
    # kick volume, read by blend._proj_volume before it falls back to makes + misses
    "fg_attempts": ("fga",),
    "xp_attempts": ("xpa",),
}
# a 50+ bucket goes to 50-59 only when the row has no finer split
KICKER_50P = {"fg_made_50_59": ("fgm_50p", ("fgm_50_59", "fgm_60p")),
              "fg_missed_50_59": ("fgmiss_50p", ("fgmiss_50_59", "fgmiss_60p"))}
DST_MAP = {
    "points_allowed": ("pts_allow",),
    "net_yards_allowed": ("yds_allow",),
    "def_sacks": ("sack",),
    "def_interceptions": ("int",),
    "def_fumble_recoveries": ("fum_rec",),
    "def_safeties": ("safe",),
    "def_blocked_kicks": ("blk_kick",),
    "def_tds": ("def_td",),
    "st_tds": ("st_td",),
    "def_conversion_returns": ("def_2pt",),
}
NO_ADP = 999.0


def season_games(season: int) -> int:
    """Regular-season games per team: 17 since 2021, 16 before."""
    return 17 if int(season) >= 2021 else 16


def nflverse_team(sleeper_team: str | None) -> str:
    if not sleeper_team:
        return ""
    return idn.SLEEPER_TO_NFLVERSE_TEAM.get(sleeper_team, sleeper_team)


def _num(v) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _sum_keys(stats: dict, keys: tuple) -> float | None:
    vals = [_num(stats.get(k)) for k in keys if k in stats]
    vals = [v for v in vals if v is not None]
    return sum(vals) if vals else None


def map_stats(stats: dict, pos: str) -> dict:
    """Sleeper stat dict -> {engine stat: value}, same units as the input (totals stay totals)."""
    out: dict = {}
    if pos == "DEF":
        for eng, keys in DST_MAP.items():
            v = _sum_keys(stats, keys)
            if v is not None:
                out[eng] = v
        if "st_tds" not in out:
            v = _sum_keys(stats, ("def_kr_td", "def_pr_td"))
            if v is not None:
                out["st_tds"] = v
        return out
    for eng, keys in PLAYER_MAP.items():
        v = _sum_keys(stats, keys)
        if v is not None:
            out[eng] = v
    if pos == "K":
        for eng, keys in KICKER_MAP.items():
            v = _sum_keys(stats, keys)
            if v is not None:
                out[eng] = v
        for eng, (bucket, split) in KICKER_50P.items():
            if bucket in stats and not any(k in stats for k in split):
                v = _num(stats.get(bucket))
                if v is not None:
                    out[eng] = v
    return out


def _name(row: dict) -> str:
    p = row.get("player") or {}
    return " ".join(x for x in (p.get("first_name"), p.get("last_name")) if x) or str(row.get("player_id"))


def _position(row: dict) -> tuple[str | None, list]:
    pos = (row.get("player") or {}).get("position")
    if pos in POSITIONS:
        return pos, []
    if pos == "FB":
        return "RB", ["Sleeper lists him as FB; treated as RB"]
    return None, []


def from_sleeper(rows: list[dict], *, weekly: bool, sleeper_to_gsis: dict, season: int,
                 identity_notes: dict | None = None) -> list[ProjPlayer]:
    """Sleeper projection rows -> ProjPlayer, per game, keyed by GSIS id (players) or team (DST).

    sleeper_to_gsis: Sleeper id -> GSIS id (None or absent = unresolved; kept
    as key "sleeper:<id>" with a flag). identity_notes: Sleeper id -> a
    plain-words caveat to attach (e.g. resolved by Sleeper's own gsis_id only).
    Rows with no projected stat and no real ADP are placeholders and dropped.
    Duplicate rows for one Sleeper id keep the most recently modified.
    """
    src = SRC_SLEEPER_WEEK if weekly else SRC_SLEEPER_SEASON
    cap = season_games(season)
    identity_notes = identity_notes or {}
    latest: dict = {}
    for r in rows:
        sid = str(r.get("player_id") or "")
        if not sid:
            continue
        prev = latest.get(sid)
        if prev is None or (r.get("last_modified") or 0) > (prev.get("last_modified") or 0):
            latest[sid] = r
    out: list[ProjPlayer] = []
    for sid, r in latest.items():
        pos, flags = _position(r)
        if pos is None:
            continue
        stats = r.get("stats") or {}
        mapped = map_stats(stats, pos)
        adp = _num(stats.get("adp_half_ppr"))
        adp = None if adp is None or adp >= NO_ADP else adp
        if not mapped and adp is None:
            continue
        if not mapped:
            flags.append("Sleeper carries only a placeholder for him (ADP, no projected stats)")
        gp = _num(stats.get("gp"))
        per_game: dict = {}
        games = 0.0
        if weekly:
            per_game = dict(mapped)
            if gp is not None and gp < 1:
                flags.append(f"weekly projection gp {gp:g} (Sleeper expects him to miss or share the game)")
        elif mapped:
            if not gp or gp <= 0:
                flags.append("season projection has no games played; per-game stats unavailable")
            else:
                # Sleeper's gp counts weeks, not games: a full-time starter carries
                # 18 in a 17-game season (Allen 2026; Hurts 2023 after playing 17),
                # so the totals are spread over the games he can actually play
                games = min(gp, float(cap))
                per_game = {k: v / games for k, v in mapped.items()}
                if gp > cap:
                    flags.append(f"Sleeper projects gp {gp:g} > {cap} scheduled games; capped")
        elif gp is not None:
            games = min(gp, float(cap))
        if pos == "DEF" and per_game:
            per_game["games_played"] = 1.0
        team = nflverse_team(r.get("team") or (r.get("player") or {}).get("team"))
        if pos == "DEF":
            key_team = idn.dst_team(sid)
            if key_team:
                key, team = key_team, key_team
            else:
                key = f"sleeper:{sid}"
                flags.append(f"Sleeper DEF id {sid} is not a known NFL team")
        else:
            gsis = sleeper_to_gsis.get(sid)
            if gsis:
                key = gsis
            else:
                key = f"sleeper:{sid}"
                flags.append("no exact GSIS identity; his history cannot be joined")
        if sid in identity_notes:
            flags.append(identity_notes[sid])
        out.append(ProjPlayer(key=key, pos=pos, name=_name(r), team=team, games=games, per_game=per_game,
                              sources={k: src for k in per_game}, sleeper_id=sid, adp=adp, flags=flags))
    out.sort(key=lambda p: (p.pos, p.key))
    return out


def unmapped_keys(rows: list[dict]) -> dict[str, int]:
    """Sleeper stat keys this module ignores, with row counts: an audit for new keys."""
    used = {k for m in (PLAYER_MAP, KICKER_MAP, DST_MAP) for keys in m.values() for k in keys}
    used |= {"fgm_50p", "fgmiss_50p", "gp", "adp_half_ppr"}
    out: dict = {}
    for r in rows:
        for k in (r.get("stats") or {}):
            if k not in used:
                out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


# -- identity --------------------------------------------------------------


@dataclass
class Resolution:
    gsis: dict = field(default_factory=dict)      # sleeper id -> GSIS id or None
    notes: dict = field(default_factory=dict)     # sleeper id -> plain-words caveat
    method: str = ""                              # "exact" or "sleeper_dict_only"
    roster_files: list = field(default_factory=list)


def roster_files(season: int, cache_dir: Path = nsrc.CACHE_DIR) -> list[Path]:
    """nflverse weekly roster files for the season and up to four before it (the pipeline's window)."""
    out = []
    for y in range(max(2022, int(season) - 4), int(season) + 1):
        p = nsrc.local_path(nsrc.SOURCES["weekly_rosters"], y, cache_dir)
        if p.exists():
            out.append(p)
    return out


def resolve_sleeper_ids(sleeper_ids, season: int, *, con=None, sleeper_meta: dict | None = None,
                        cache_dir: Path = nsrc.CACHE_DIR, overrides: dict | None = None) -> Resolution:
    """Sleeper ids -> GSIS through identity.resolve (exact, multi-method, no name joins).

    Reads Sleeper player metadata from data/league.sqlite3 read-only unless
    sleeper_meta is given. With no nflverse roster files on disk it falls back
    to Sleeper's own gsis_id alone -- identity.py documents that field swaps
    real players, so every such mapping carries a caveat.
    """
    ids = sorted({str(s) for s in sleeper_ids if s and not idn.dst_team(str(s))})
    if sleeper_meta is None:
        from leaguepage.worstball import league_source as ls
        own = con is None
        con = ls.connect() if own else con
        try:
            sleeper_meta = ls.sleeper_players(con)
        finally:
            if own:
                con.close()
    files = roster_files(season, cache_dir)
    res = Resolution(roster_files=[str(p) for p in files])
    if overrides is None:
        overrides = idn.load_overrides()
    if files:
        res.method = "exact"
        index = idn.roster_file_index(files)
        for sid, m in idn.resolve(ids, sleeper_meta, index, overrides).items():
            res.gsis[sid] = m.gsis_id if idn.usable(m) else None
            if m.state == idn.CONFLICT:
                res.notes[sid] = "identity sources disagree (CONFLICT); not joined to history"
        return res
    res.method = "sleeper_dict_only"
    empty = ({}, {}, {})
    for sid, m in idn.resolve(ids, sleeper_meta, empty, overrides).items():
        res.gsis[sid] = m.gsis_id if idn.usable(m) else None
        if res.gsis[sid]:
            res.notes[sid] = "identity from Sleeper's gsis_id alone (nflverse roster files missing); unverified"
    return res


# -- FantasyPros ECR -------------------------------------------------------

_FP_TEAM = {"JAC": "JAX", "LAR": "LA", "FA": ""}


def ecr_key(name: str, pos: str, team: str) -> tuple:
    pos = "DEF" if pos in ("DST", "DEF") else pos
    # a defense's identity is its team; names differ by source ("Eagles" vs "Philadelphia Eagles")
    return ("" if pos == "DEF" else normalize_name(name), pos, team or "")


def ecr_ranks(path: Path = ECR_PATH) -> dict[tuple, int]:
    """(normalized name, position, nflverse team) -> FantasyPros rank. DST is position DEF, name ''."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    out: dict = {}
    for p in data.get("players", []):
        team = _FP_TEAM.get(p.get("team") or "", p.get("team") or "")
        team = nflverse_team(team)
        k = ecr_key(p.get("name", ""), p.get("position", ""), team)
        # keep the better rank on a (rare) duplicate key; it is the one a drafter sees first
        if k not in out or p["rank"] < out[k]:
            out[k] = int(p["rank"])
    return out


def apply_ecr(players: list[ProjPlayer], ranks: dict[tuple, int]) -> list[tuple]:
    """Set ProjPlayer.ecr by exact normalized name+position+team; returns the ECR keys nobody matched.

    A key two players share is ambiguous: neither gets the rank, both get a flag.
    """
    by_key: dict = {}
    for p in players:
        by_key.setdefault(ecr_key(p.name, p.pos, p.team), []).append(p)
    matched = set()
    for k, rank in ranks.items():
        hits = by_key.get(k, [])
        if len(hits) == 1:
            hits[0].ecr = rank
            matched.add(k)
        elif len(hits) > 1:
            for p in hits:
                p.flags.append(f"FantasyPros rank {rank} matches more than one player by name/team; not applied")
            matched.add(k)
    return sorted(k for k in ranks if k not in matched)
