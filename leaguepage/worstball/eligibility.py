"""Who may start in a Worst Ball week: participation states from verified evidence.

The rule that keeps the game honest: an inactive player must never be a
better start than an active one who played badly. Under Balanced v0.2 most
real starters score below zero (recon E: 58% of QB1s, 77% of WR1s), so a
player who did not play -- a natural 0 -- would otherwise be the best start
on the roster. Only a player with QUALIFYING participation is eligible;
every other state is ineligible, and a slot nobody eligible can fill takes
the league's vacancy penalty instead of a free zero.

States (one per rostered player per week):

  PLAYED                 took snaps and had at least one scoring opportunity
                         (non-kneel pass attempt or sack, non-kneel carry,
                         target, FG/XP attempt)
  ACTIVE_NO_OPPORTUNITY  took snaps but had no scoring opportunity -- a QB
                         who only knelt, a kicker with no attempts
  ACTIVE_DNP             on the active roster but took no snaps
  INACTIVE               on the gameday inactive list (roster status INA)
  BYE                    his NFL team did not play
  NOT_ON_NFL_ROSTER      reserve/IR, practice squad, cut, or no roster row
  PENDING                his game has not finished
  UNKNOWN                game finished but no participation evidence yet
                         (snap counts late, identity unresolved)

Evidence: PFR snap counts (via nflverse; PFR id -> GSIS through players.csv),
nflverse weekly roster status, the stat line itself, and play-by-play
kicker involvement. Recon D: INA matched zero participation on all 2,242
2026 rows; 636 player-games had snaps and no stats row, so snaps (not stat
rows) are the primary evidence.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from leaguepage.nfl_stats import derive
from leaguepage.nfl_stats import sources as src
from leaguepage.worstball import stats as st

PLAYED = "PLAYED"
ACTIVE_NO_OPPORTUNITY = "ACTIVE_NO_OPPORTUNITY"
ACTIVE_DNP = "ACTIVE_DNP"
INACTIVE = "INACTIVE"
BYE = "BYE"
NOT_ON_NFL_ROSTER = "NOT_ON_NFL_ROSTER"
PENDING = "PENDING"
UNKNOWN = "UNKNOWN"
ELIGIBLE_STATES = frozenset({PLAYED})
# States that mean "we do not know yet": the week cannot be FINAL with any.
UNSETTLED_STATES = frozenset({PENDING, UNKNOWN})

# Scrimmage or kicking opportunities only. A fumble or a return TD on its own
# (a muffed punt by a returner with no snaps on offense) does not make a player
# a starter (critic 2: 125 lines were eligible only through a fumble, +2.90 avg).
OPPORTUNITY_STATS = ("pass_attempts", "sacks_taken", "rush_attempts", "targets", "fg_made", "fg_missed_0_29",
                     "fg_missed_30_39", "fg_missed_40_49", "fg_missed_50_59", "fg_missed_60_plus",
                     "fg_blocked", "xp_made", "xp_missed", "xp_blocked")


@dataclass(frozen=True)
class Participation:
    state: str
    reason: str
    snaps: int | None = None


@dataclass
class ParticipationIndex:
    season: int
    snaps: dict            # (game_id, gsis) -> (offense, defense, st)
    roster_status: dict    # (week, gsis) -> (status, team)
    snap_games: set        # game_ids that have any snap rows
    revisions: dict = None  # source key -> provenance (sha256, updated_at)


def load_participation(season: int, cache_dir=src.CACHE_DIR) -> ParticipationIndex:
    from leaguepage.nfl_stats import fetch
    manifest = fetch.load_manifest(cache_dir / "manifest.json")
    # same provenance check as the stat files: a file edited behind the manifest stops the run
    revisions = {key: fetch.revision(src.SOURCES[key], s, cache_dir, manifest)
                 for key, s in (("players", None), ("snap_counts", season), ("weekly_rosters", season))}
    pfr_to_gsis: dict = {}
    conflicts: set = set()
    for r in derive.iter_rows(src.local_path(src.SOURCES["players"], None, cache_dir), ("gsis_id", "pfr_id")):
        pfr, gsis = (r["pfr_id"] or "").strip(), (r["gsis_id"] or "").strip()
        if pfr and gsis and pfr != "NA" and gsis != "NA":
            if pfr in pfr_to_gsis and pfr_to_gsis[pfr] != gsis:
                conflicts.add(pfr)
            pfr_to_gsis[pfr] = gsis
    for pfr in conflicts:
        del pfr_to_gsis[pfr]   # ambiguous PFR ids give no evidence at all
    snaps: dict = {}
    games: set = set()
    for r in derive.iter_rows(src.local_path(src.SOURCES["snap_counts"], season, cache_dir),
                              src.SOURCES["snap_counts"].required_columns):
        games.add(r["game_id"])
        gsis = pfr_to_gsis.get(r["pfr_player_id"])
        if not gsis:
            continue
        snaps[(r["game_id"], gsis)] = tuple(int(float(r[k] or 0)) for k in ("offense_snaps", "defense_snaps",
                                                                             "st_snaps"))
    status: dict = {}
    for r in derive.iter_rows(src.local_path(src.SOURCES["weekly_rosters"], season, cache_dir),
                              src.SOURCES["weekly_rosters"].required_columns):
        if r["game_type"] != "REG" and r["game_type"] != "POST":
            continue
        gsis = (r["gsis_id"] or "").strip()
        if gsis and gsis != "NA":
            status[(int(r["week"]), gsis)] = (r["status"], r["team"])
    return ParticipationIndex(season, snaps, status, games, revisions)


def had_opportunity(line: st.StatLine | None) -> bool:
    if line is None:
        return False
    for stat in OPPORTUNITY_STATS:
        v, s = st.stat_value(line, stat)
        if s == st.OK and v:
            return True
    return False


def player_participation(*, game_id: str | None, game_completed: bool, gsis: str, week: int,
                         line: st.StatLine | None, index: ParticipationIndex,
                         kickers_in_game: set | None = None) -> Participation:
    if game_id is None:
        return Participation(BYE, "his NFL team had no game this week")
    if not game_completed:
        return Participation(PENDING, "game not final")
    status, _team = index.roster_status.get((week, gsis), (None, None))
    snap = index.snaps.get((game_id, gsis))
    total_snaps = sum(snap) if snap else 0
    played_evidence = total_snaps > 0 or (line is not None and line.source.get("stats_row")) \
        or gsis in (kickers_in_game or set())
    if played_evidence:
        if had_opportunity(line):
            return Participation(PLAYED, f"{total_snaps} snaps" if snap else "stat line", total_snaps)
        return Participation(ACTIVE_NO_OPPORTUNITY, f"{total_snaps} snaps, no scoring opportunity", total_snaps)
    if status == "INA":
        return Participation(INACTIVE, "gameday inactive")
    if status in ("RES", "DEV", "CUT", "RET", "EXE"):
        return Participation(NOT_ON_NFL_ROSTER, f"NFL roster status {status}")
    if game_id not in index.snap_games:
        return Participation(UNKNOWN, "snap counts not published for this game yet")
    if status == "ACT":
        return Participation(ACTIVE_DNP, "active, no snaps")
    return Participation(UNKNOWN if status is None else NOT_ON_NFL_ROSTER,
                         "no NFL roster row this week" if status is None else f"NFL roster status {status}")


def dst_participation(*, game_id: str | None, game_completed: bool) -> Participation:
    if game_id is None:
        return Participation(BYE, "team had no game this week")
    if not game_completed:
        return Participation(PENDING, "game not final")
    return Participation(PLAYED, "game played")


def eligible(p: Participation) -> bool:
    return p.state in ELIGIBLE_STATES


def kicker_ids(pbp_derived: dict, game_id: str) -> set:
    return set(pbp_derived.get("kickers", {}).get(game_id, ()))


def summarize(states: list[Participation]) -> dict:
    out: dict = defaultdict(int)
    for p in states:
        out[p.state] += 1
    return dict(out)
