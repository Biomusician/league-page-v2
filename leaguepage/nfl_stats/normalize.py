"""nflverse files -> normalized Worst Ball stat lines (player-game and DST team-game).

Field map (each verified against play-by-play for every 2025-2026 game,
recon A and C; see docs/worstball/DATA_SOURCES.md):

  pass_attempts      stats_player.attempts (spikes included, sacks not)
  pass_completions   stats_player.completions
  pass_yards         stats_player.passing_yards
  pass_interceptions stats_player.passing_interceptions
  sacks_taken        stats_player.sacks_suffered
  pass_tds           stats_player.passing_tds
  rush_attempts      stats_player.carries - pbp kneel-downs by that rusher
  rush_yards         stats_player.rushing_yards - yards on those kneel-downs
  rush_tds           stats_player.rushing_tds
  targets/receptions/rec_yards/rec_tds   stats_player.*
  drops              FTN is_drop on the player's own uncompleted targets,
                     only when the game passes the charting-completeness test
  uncatchable_targets / catchable_misses   the rest of those uncompleted
                     targets: FTN is_catchable_ball FALSE, else TRUE (same gate)
  fg_made_<bucket>   stats_player fg_made_0_19+20_29, 30_39, ... 60_ (must
                     sum to fg_made)
  fumbles            stats_player.fumbles_total   (every fumble, once)
  fumbles_lost       stats_player.fumbles_lost_total
  two_pt_conversions passing_ + rushing_ + receiving_2pt_conversions
  return_tds         pbp: return TD scored by the kick/punt returner
  fg_missed_<bucket> stats_player fg_missed_0_19+20_29, 30_39, ... 60_
                     (blocked kicks are excluded from these; fg_blocked)
  xp_*               stats_player pat_made / pat_missed / pat_blocked

DST (team T, opponent O, game G):
  points_allowed     O's points minus O's defensive TDs and the tries after
                     them, defensive conversion returns, and safeties scored
                     against T's offense; the classified total must equal O's
                     final score from the schedule or the stat is INVALID
  net_yards_allowed  O.passing_yards - |O.sack_yards_lost| + O.rushing_yards
  def_sacks          O.sacks_suffered (def_sacks misses unattributed sacks)
  def_interceptions  T.def_interceptions
  def_fumble_recoveries T.fumble_recovery_opp (includes muffed-punt recoveries)
  def_safeties       T.def_safeties
  def_blocked_kicks  T.def_fg_blocks + def_pat_blocks + def_punt_blocks
  def_tds / st_tds   pbp TDs scored by T on scrimmage / special-teams plays
                     (stats_team.def_tds misses fumble-return TDs)
  def_conversion_returns T.def_2pt_made

A stat whose source value is blank is NULL, never zero. A required column
that disappears raises instead of zeroing a stat.
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from leaguepage.nfl_stats import derive, fetch
from leaguepage.nfl_stats import sources as src
from leaguepage.worstball import stats as st

FG_MADE_BUCKETS = {
    "fg_made_0_29": ("fg_made_0_19", "fg_made_20_29"),
    "fg_made_30_39": ("fg_made_30_39",),
    "fg_made_40_49": ("fg_made_40_49",),
    "fg_made_50_59": ("fg_made_50_59",),
    "fg_made_60_plus": ("fg_made_60_",),
}
CHARTED_SPLIT = ("drops", "uncatchable_targets", "catchable_misses")

FG_BUCKETS = {
    "fg_missed_0_29": ("fg_missed_0_19", "fg_missed_20_29"),
    "fg_missed_30_39": ("fg_missed_30_39",),
    "fg_missed_40_49": ("fg_missed_40_49",),
    "fg_missed_50_59": ("fg_missed_50_59",),
    "fg_missed_60_plus": ("fg_missed_60_",),
}

PLAYER_FIELDS = {
    "pass_attempts": "stats_player.attempts",
    "pass_completions": "stats_player.completions",
    "pass_yards": "stats_player.passing_yards",
    "pass_interceptions": "stats_player.passing_interceptions",
    "sacks_taken": "stats_player.sacks_suffered",
    "pass_tds": "stats_player.passing_tds",
    "rush_attempts": "stats_player.carries - pbp kneels",
    "rush_yards": "stats_player.rushing_yards - pbp kneel yards",
    "rush_tds": "stats_player.rushing_tds",
    "targets": "stats_player.targets",
    "receptions": "stats_player.receptions",
    "rec_yards": "stats_player.receiving_yards",
    "rec_tds": "stats_player.receiving_tds",
    "drops": "ftn_charting.is_drop on uncompleted targets",
    "uncatchable_targets": "ftn_charting.is_catchable_ball FALSE on uncompleted, undropped targets",
    "catchable_misses": "ftn_charting.is_catchable_ball TRUE on uncompleted, undropped targets",
    "fg_made_0_29": "stats_player.fg_made_0_19+fg_made_20_29",
    "fg_made_30_39": "stats_player.fg_made_30_39",
    "fg_made_40_49": "stats_player.fg_made_40_49",
    "fg_made_50_59": "stats_player.fg_made_50_59",
    "fg_made_60_plus": "stats_player.fg_made_60_",
    "fumbles": "stats_player.fumbles_total",
    "fumbles_lost": "stats_player.fumbles_lost_total",
    "two_pt_conversions": "stats_player.passing_+rushing_+receiving_2pt_conversions",
    "return_tds": "pbp return_touchdown by returner",
    "fg_made": "stats_player.fg_made",
    "fg_missed_0_29": "stats_player.fg_missed_0_19+fg_missed_20_29",
    "fg_missed_30_39": "stats_player.fg_missed_30_39",
    "fg_missed_40_49": "stats_player.fg_missed_40_49",
    "fg_missed_50_59": "stats_player.fg_missed_50_59",
    "fg_missed_60_plus": "stats_player.fg_missed_60_",
    "fg_blocked": "stats_player.fg_blocked",
    "xp_made": "stats_player.pat_made",
    "xp_missed": "stats_player.pat_missed",
    "xp_blocked": "stats_player.pat_blocked",
}
DST_FIELDS = {
    "points_allowed": "pbp scoring plays (offense+ST of opponent) vs schedule final",
    "net_yards_allowed": "opp stats_team.passing_yards-|sack_yards_lost|+rushing_yards",
    "games_played": "schedules (completed game)",
    "def_sacks": "opp stats_team.sacks_suffered",
    "def_interceptions": "stats_team.def_interceptions",
    "def_fumble_recoveries": "stats_team.fumble_recovery_opp",
    "def_safeties": "stats_team.def_safeties",
    "def_blocked_kicks": "stats_team.def_fg_blocks+def_pat_blocks+def_punt_blocks",
    "def_tds": "pbp defensive TDs",
    "st_tds": "pbp special-teams TDs",
    "def_conversion_returns": "stats_team.def_2pt_made",
}
EXCLUDED_FROM_ALLOWED = ("def_td", "conv_after_def_td", "def_conv", "safety_vs_offense")


def parse_count(v: str) -> int | None:
    """'3' -> 3, '3.0' -> 3, '' / 'NA' -> None. Anything else raises."""
    if v is None or v in ("", "NA"):
        return None
    f = float(v)
    if f != int(f):
        raise ValueError(f"non-integer count {v!r}")
    return int(f)


@dataclass
class SeasonData:
    """Everything one season needs, loaded once."""
    season: int
    stats_player: dict          # (game_id, gsis) -> row
    stats_team: dict            # (game_id, team) -> row
    pbp: dict                   # derive_pbp output
    ftn: dict | None            # derive_ftn output (None when charting not loaded)
    schedule: dict              # game_id -> schedule row
    revisions: dict             # source key -> revision dict


def load_schedule(cache_dir: Path = src.CACHE_DIR) -> dict:
    path = src.local_path(src.SOURCES["schedules"], None, cache_dir)
    return {r["game_id"]: r for r in derive.iter_rows(path, src.SOURCES["schedules"].required_columns)}


def load_season(season: int, *, charted: bool = True, cache_dir: Path = src.CACHE_DIR,
                schedule: dict | None = None) -> SeasonData:
    manifest = fetch.load_manifest(cache_dir / "manifest.json")
    revs = {}

    def rev(key, s):
        revs[key] = fetch.revision(src.SOURCES[key], s, cache_dir, manifest)
        return revs[key]

    sp_src = src.SOURCES["stats_player"]
    rev("stats_player", season)
    sp: dict = {}
    for r in derive.iter_rows(src.local_path(sp_src, season, cache_dir), sp_src.required_columns):
        if not r["player_id"] or r["player_id"] == "NA":
            continue   # nflverse ships one blank-id row a week (recon D)
        key = (r["game_id"], r["player_id"])
        if key in sp:
            raise ValueError(f"duplicate stats_player row {key}")
        sp[key] = r
    tm_src = src.SOURCES["stats_team"]
    rev("stats_team", season)
    tm: dict = {}
    for r in derive.iter_rows(src.local_path(tm_src, season, cache_dir), tm_src.required_columns):
        key = (r["game_id"], r["team"])
        if key in tm:
            raise ValueError(f"duplicate stats_team row {key}")
        tm[key] = r
    derived_dir = src.WB_DATA_DIR / "cache" / "derived" if cache_dir == src.CACHE_DIR else cache_dir / "derived"
    p = rev("pbp", season)
    pbp = derive.cached("pbp", src.local_path(src.SOURCES["pbp"], season, cache_dir), p["sha256"], derived_dir,
                        src.SOURCES["pbp"].required_columns)
    ftn = None
    if charted:
        f = rev("ftn_charting", season)
        ftn = derive.cached("ftn", src.local_path(src.SOURCES["ftn_charting"], season, cache_dir), f["sha256"],
                            derived_dir, src.SOURCES["ftn_charting"].required_columns)
    if schedule is None:
        schedule = load_schedule(cache_dir)
    revs["schedules"] = fetch.revision(src.SOURCES["schedules"], None, cache_dir, manifest)
    sched = {g: r for g, r in schedule.items() if r["season"] == str(season)}
    return SeasonData(season, sp, tm, pbp, ftn, sched, revs)


def completed_games(sd: SeasonData, week: int, game_type: str = "REG") -> list[str]:
    """A game is complete only when BOTH scores are published."""
    return sorted(g for g, r in sd.schedule.items()
                  if r["game_type"] == game_type and int(r["week"]) == week
                  and r["home_score"] not in ("", "NA") and r["away_score"] not in ("", "NA"))


def game_scoring_ok(sd: SeasonData, game_id: str) -> bool:
    """Classified pbp scoring reproduces both teams' final scores."""
    sched = sd.schedule.get(game_id)
    if sched is None:
        return False
    scored = sd.pbp["scoring"].get(game_id, {})
    for side in ("home", "away"):
        final = parse_count(sched[f"{side}_score"]) if sched[f"{side}_score"] not in ("", "NA") else None
        team_pts = scored.get(sched[f"{side}_team"], {})
        if final is None or sum(team_pts.values()) != final or "conv_after_unknown" in team_pts:
            return False
    return True


def scheduled_games(sd: SeasonData, week: int, game_type: str = "REG") -> list[str]:
    return sorted(g for g, r in sd.schedule.items() if r["game_type"] == game_type and int(r["week"]) == week)


def _fingerprint(values: dict, status: dict, revs: list) -> str:
    blob = json.dumps({"v": values, "s": status, "r": revs}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _season_type(game_type: str) -> str:
    return "REG" if game_type == "REG" else "POST"


def player_line(sd: SeasonData, game_id: str, gsis: str, *, team: str = "", name: str = "",
                position: str = "") -> st.StatLine:
    """The line for one player-game. A player with no stats_player row is a
    known zero line only because the caller established participation; this
    function records that the row was absent."""
    sched = sd.schedule[game_id]
    row = sd.stats_player.get((game_id, gsis))
    values: dict = {}
    status: dict = {}
    files = ["stats_player", "pbp"] + (["ftn_charting"] if sd.ftn is not None else [])
    revs = [sd.revisions[k]["sha256"] for k in files if k in sd.revisions]
    if row is not None:
        team = row["team"]
        name = name or row["player_display_name"]
        position = position or row["position"]

        bad_fields: set = set()

        def g(field):
            try:
                return parse_count(row[field])
            except ValueError:
                bad_fields.add(field)
                return None

        simple = {
            "pass_attempts": "attempts", "pass_completions": "completions", "pass_yards": "passing_yards",
            "pass_interceptions": "passing_interceptions", "sacks_taken": "sacks_suffered",
            "pass_tds": "passing_tds", "rush_tds": "rushing_tds", "targets": "targets",
            "receptions": "receptions", "rec_yards": "receiving_yards", "rec_tds": "receiving_tds",
            "fumbles": "fumbles_total", "fumbles_lost": "fumbles_lost_total", "fg_made": "fg_made",
            "fg_blocked": "fg_blocked", "xp_made": "pat_made", "xp_missed": "pat_missed",
            "xp_blocked": "pat_blocked",
        }
        for stat, field in simple.items():
            values[stat] = g(field)
            if field in bad_fields:
                status[stat] = st.INVALID
        kneel_n, kneel_y = sd.pbp["kneels"].get(f"{game_id}|{gsis}", (0, 0))
        carries, ryds = g("carries"), g("rushing_yards")
        values["rush_attempts"] = None if carries is None else carries - kneel_n
        values["rush_yards"] = None if ryds is None else ryds - kneel_y
        for stat, field in (("rush_attempts", "carries"), ("rush_yards", "rushing_yards")):
            if field in bad_fields:
                status[stat] = st.INVALID
        parts = [g(f) for f in ("passing_2pt_conversions", "rushing_2pt_conversions", "receiving_2pt_conversions")]
        values["two_pt_conversions"] = None if None in parts else sum(parts)
        if bad_fields & {"passing_2pt_conversions", "rushing_2pt_conversions", "receiving_2pt_conversions"}:
            status["two_pt_conversions"] = st.INVALID
        for stat, fields in FG_BUCKETS.items():
            vals = [g(f) for f in fields]
            values[stat] = None if None in vals else sum(vals)
            if bad_fields & set(fields):
                status[stat] = st.INVALID
        missed = g("fg_missed")
        bucketed = [values[s] for s in FG_BUCKETS]
        if missed is not None and None not in bucketed and missed != sum(bucketed):
            for s in FG_BUCKETS:
                status[s] = st.INVALID
        for stat, fields in FG_MADE_BUCKETS.items():
            vals = [g(f) for f in fields]
            values[stat] = None if None in vals else sum(vals)
            if bad_fields & set(fields):
                status[stat] = st.INVALID
        made = values["fg_made"]
        made_bucketed = [values[s] for s in FG_MADE_BUCKETS]
        if made is not None and None not in made_bucketed and made != sum(made_bucketed):
            for s in FG_MADE_BUCKETS:
                status[s] = st.INVALID
        if values["rush_attempts"] is not None and values["rush_attempts"] < 0:
            status["rush_attempts"] = st.INVALID
    else:
        values = {s: 0 for s in st.PLAYER_STATS}
    # Consistency gate: play-by-play must count the same carries, targets and
    # pass attempts as the weekly row (it does for every 2026 player-game). A
    # disagreement means one file is truncated or changed, so the stats that
    # depend on pbp -- kneels, return TDs, drops -- cannot be trusted; and a
    # player with plays but no stats row is a missing row, not a zero line.
    touch = sd.pbp.get("touches", {}).get(f"{game_id}|{gsis}", (0, 0, 0))
    expect = (0, 0, 0) if row is None else tuple(
        (parse_count(row[f]) or 0) if f not in bad_fields else -1 for f in ("carries", "targets", "attempts"))
    pbp_mismatch = tuple(touch) != expect
    if row is None and pbp_mismatch:
        status.update({s: st.INVALID for s in st.PLAYER_STATS})
    elif pbp_mismatch:
        for s in ("rush_attempts", "rush_yards", "return_tds") + CHARTED_SPLIT:
            status[s] = st.INVALID
    if not game_scoring_ok(sd, game_id):
        status["return_tds"] = st.INVALID
    values["return_tds"] = sd.pbp["return_tds"].get(f"{game_id}|{gsis}", 0)

    # drops: charted only, and only when the whole game is charted
    targets = sd.pbp["targets"].get(game_id, [])
    own = [t for t in targets if t[1] == gsis]
    # (the split of uncaught targets follows exactly the same gate)
    if sd.ftn is None:
        for s in CHARTED_SPLIT:
            status[s] = st.NOT_APPLICABLE
            values[s] = None
    elif status.get("drops") == st.INVALID:
        for s in CHARTED_SPLIT:
            values[s] = None
    elif not own:
        for s in CHARTED_SPLIT:
            values[s] = 0            # no targets, nothing to drop
    else:
        ftn_game = sd.ftn["games"].get(game_id)
        ok, why = derive.game_charting_complete(targets, ftn_game)
        if ok:
            split = derive.uncaught_by_receiver(targets, ftn_game).get(gsis, [0, 0, 0])
            for s, n in zip(CHARTED_SPLIT, split):
                values[s] = n
        else:
            for s in CHARTED_SPLIT:
                values[s] = None
                status[s] = st.NOT_YET_AVAILABLE if ftn_game is None else st.COVERAGE_INCOMPLETE
    for s, v in values.items():
        if v is None and s not in status:
            status[s] = st.NULL
    opponent = sched["home_team"] if sched["away_team"] == team else sched["away_team"]
    source = {
        "revision": {k: sd.revisions[k]["sha256"][:16] for k in files if k in sd.revisions},
        "timestamp": max((sd.revisions[k]["updated_at"] for k in files if k in sd.revisions), default=""),
        "fingerprint": _fingerprint(values, status, revs),
        "attribution": src.NFLVERSE_ATTRIBUTION + ("; " + src.FTN_ATTRIBUTION if sd.ftn is not None else ""),
        "fields": dict(PLAYER_FIELDS),
        "stats_row": row is not None,
        # for the Normal Fantasy Mirror, which counts kneels and needs made-FG distances
        "kneels": list(sd.pbp["kneels"].get(f"{game_id}|{gsis}", (0, 0))),
        "fg_made_buckets": None if row is None else {
            "fg_made_0_39": sum(parse_count(row[f]) or 0 for f in ("fg_made_0_19", "fg_made_20_29",
                                                                   "fg_made_30_39")),
            "fg_made_40_49": parse_count(row["fg_made_40_49"]) or 0,
            "fg_made_50_59": parse_count(row["fg_made_50_59"]) or 0,
            "fg_made_60_plus": parse_count(row["fg_made_60_"]) or 0},
    }
    return st.StatLine(season=sd.season, week=int(sched["week"]), season_type=_season_type(sched["game_type"]),
                       game_id=game_id, entity_type=st.PLAYER, entity_id=gsis, team=team, opponent=opponent,
                       values=values, status=status, source=source, name=name or gsis, position=position)


def dst_line(sd: SeasonData, game_id: str, team: str) -> st.StatLine:
    sched = sd.schedule[game_id]
    if team not in (sched["home_team"], sched["away_team"]):
        raise ValueError(f"{team} did not play in {game_id}")
    opp = sched["home_team"] if sched["away_team"] == team else sched["away_team"]
    mine, theirs = sd.stats_team.get((game_id, team)), sd.stats_team.get((game_id, opp))
    values: dict = {"games_played": 1}
    status: dict = {}
    if mine is None or theirs is None:
        for s in st.DST_STATS:
            if s != "games_played":
                values[s] = None
                status[s] = st.NOT_YET_AVAILABLE
    else:
        corrupt: set = set()

        def g(row, field, stat=None):
            try:
                return parse_count(row[field])
            except ValueError:
                corrupt.add(stat or field)
                return None
        py, sy, ry = (g(theirs, f, "net_yards_allowed") for f in ("passing_yards", "sack_yards_lost",
                                                                   "rushing_yards"))
        values["net_yards_allowed"] = None if None in (py, sy, ry) else py - abs(sy) + ry
        values["def_sacks"] = g(theirs, "sacks_suffered", "def_sacks")
        values["def_interceptions"] = g(mine, "def_interceptions", "def_interceptions")
        values["def_fumble_recoveries"] = g(mine, "fumble_recovery_opp", "def_fumble_recoveries")
        values["def_safeties"] = g(mine, "def_safeties", "def_safeties")
        blocks = [g(mine, f, "def_blocked_kicks") for f in ("def_fg_blocks", "def_pat_blocks", "def_punt_blocks")]
        values["def_blocked_kicks"] = None if None in blocks else sum(blocks)
        values["def_conversion_returns"] = g(mine, "def_2pt_made", "def_conversion_returns")
        for stat in corrupt:
            status[stat] = st.INVALID
        counts = sd.pbp["td_counts"].get(game_id, {}).get(team, {})
        values["def_tds"] = counts.get("def_td", 0)
        values["st_tds"] = counts.get("st_td", 0)
        if not game_scoring_ok(sd, game_id):
            # TD counts come from the same classified plays; if those do not
            # reproduce the scoreboard, neither these nor points allowed stand
            status["def_tds"] = status["st_tds"] = st.INVALID
        scored = sd.pbp["scoring"].get(game_id, {}).get(opp, {})
        final = parse_count(sched["home_score"] if sched["home_team"] == opp else sched["away_score"])
        total = sum(scored.values())
        if final is None:
            values["points_allowed"] = None
            status["points_allowed"] = st.NOT_YET_AVAILABLE
        elif total != final or "conv_after_unknown" in scored:
            # The classification must reproduce the scoreboard exactly, or
            # we do not know which points were the defense's fault.
            values["points_allowed"] = None
            status["points_allowed"] = st.INVALID
        else:
            values["points_allowed"] = total - sum(scored.get(k, 0) for k in EXCLUDED_FROM_ALLOWED)
    for s, v in values.items():
        if v is None and s not in status:
            status[s] = st.NULL
    revs = [sd.revisions[k]["sha256"] for k in ("stats_team", "pbp", "schedules") if k in sd.revisions]
    source = {
        "revision": {k: sd.revisions[k]["sha256"][:16] for k in ("stats_team", "pbp", "schedules")
                     if k in sd.revisions},
        "timestamp": max((sd.revisions[k]["updated_at"] for k in ("stats_team", "pbp") if k in sd.revisions),
                         default=""),
        "fingerprint": _fingerprint(values, status, revs),
        "attribution": src.NFLVERSE_ATTRIBUTION,
        "fields": dict(DST_FIELDS),
    }
    return st.StatLine(season=sd.season, week=int(sched["week"]), season_type=_season_type(sched["game_type"]),
                       game_id=game_id, entity_type=st.DST, entity_id=team, team=team, opponent=opp,
                       values=values, status=status, source=source, name=f"{team} D/ST", position="DEF")


def team_game(sd: SeasonData, week: int, team: str, game_type: str = "REG") -> str | None:
    for gid in scheduled_games(sd, week, game_type):
        r = sd.schedule[gid]
        if team in (r["home_team"], r["away_team"]):
            return gid
    return None


def week_player_lines(sd: SeasonData, week: int, game_type: str = "REG") -> list[st.StatLine]:
    """Every player-game with a stats_player row in the week's completed games."""
    games = set(completed_games(sd, week, game_type))
    keys = sorted(k for k in sd.stats_player if k[0] in games)
    return [player_line(sd, g, p) for g, p in keys]


def week_dst_lines(sd: SeasonData, week: int, game_type: str = "REG") -> list[st.StatLine]:
    out = []
    for gid in completed_games(sd, week, game_type):
        r = sd.schedule[gid]
        out.extend(dst_line(sd, gid, t) for t in (r["away_team"], r["home_team"]))
    return out
