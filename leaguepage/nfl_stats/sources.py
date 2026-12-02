"""Which nflverse files Worst Ball reads, where they live, and what they are licensed under.

Every file is a GitHub release asset of nflverse/nflverse-data. The catalogue
is explicit so a provider rename shows up as a missing file, never as a
silently different column.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from leaguepage.config import DATA_DIR

REPO = "nflverse/nflverse-data"
WB_DATA_DIR = DATA_DIR / "worstball"
CACHE_DIR = WB_DATA_DIR / "cache" / "nflverse"
MANIFEST = CACHE_DIR / "manifest.json"

NFLVERSE_ATTRIBUTION = "Data: nflverse (nflverse-data), CC-BY 4.0"
FTN_ATTRIBUTION = "Charting: FTN Data via nflverse, CC-BY-SA 4.0"


@dataclass(frozen=True)
class Source:
    key: str            # short name used in evidence strings
    tag: str            # release tag
    pattern: str        # asset name, {season} substituted
    per_season: bool
    license: str
    required_columns: tuple


SOURCES = {
    "stats_player": Source(
        "stats_player", "stats_player", "stats_player_week_{season}.csv.gz", True, NFLVERSE_ATTRIBUTION,
        ("player_id", "player_display_name", "position", "season", "week", "season_type", "game_id", "team",
         "opponent_team", "completions", "attempts", "passing_yards", "passing_tds", "passing_interceptions",
         "sacks_suffered", "passing_2pt_conversions", "carries", "rushing_yards", "rushing_tds",
         "rushing_2pt_conversions", "receptions", "targets", "receiving_yards", "receiving_tds",
         "receiving_2pt_conversions", "fumbles_total", "fumbles_lost_total", "fg_made", "fg_att",
         "fg_missed", "fg_blocked", "fg_missed_list", "pat_made", "pat_att", "pat_missed", "pat_blocked",
         "fg_missed_0_19", "fg_missed_20_29", "fg_missed_30_39", "fg_missed_40_49", "fg_missed_50_59",
         "fg_missed_60_", "fg_made_0_19", "fg_made_20_29", "fg_made_30_39", "fg_made_40_49", "fg_made_50_59",
         "fg_made_60_",
         "fantasy_points", "fantasy_points_ppr"),
    ),
    "stats_team": Source(
        "stats_team", "stats_team", "stats_team_week_{season}.csv.gz", True, NFLVERSE_ATTRIBUTION,
        ("season", "week", "team", "season_type", "game_id", "opponent_team", "passing_yards",
         "sack_yards_lost", "sacks_suffered", "rushing_yards", "def_interceptions", "def_safeties",
         "def_fg_blocks", "def_pat_blocks", "def_punt_blocks", "def_2pt_made", "fumble_recovery_opp"),
    ),
    "pbp": Source(
        "pbp", "pbp", "play_by_play_{season}.csv.gz", True, NFLVERSE_ATTRIBUTION,
        ("game_id", "play_id", "season_type", "week", "posteam", "defteam", "play_type", "qb_kneel",
         "rush_attempt", "rusher_player_id", "yards_gained", "touchdown", "td_team", "td_player_id",
         "return_touchdown", "punt_returner_player_id", "kickoff_returner_player_id",
         "lateral_punt_returner_player_id", "lateral_kickoff_returner_player_id", "fumble",
         "field_goal_result", "extra_point_result", "two_point_conv_result", "defensive_two_point_conv",
         "safety", "receiver_player_id", "pass_attempt", "complete_pass", "two_point_attempt", "passer_player_id",
         "sack", "qb_kneel", "kicker_player_id"),
    ),
    "ftn_charting": Source(
        "ftn_charting", "ftn_charting", "ftn_charting_{season}.csv", True, FTN_ATTRIBUTION,
        ("nflverse_game_id", "nflverse_play_id", "season", "week", "is_drop", "is_catchable_ball",
         "n_defense_box", "date_pulled"),
    ),
    "snap_counts": Source(
        "snap_counts", "snap_counts", "snap_counts_{season}.csv.gz", True, NFLVERSE_ATTRIBUTION,
        ("game_id", "season", "game_type", "week", "pfr_player_id", "position", "team",
         "offense_snaps", "defense_snaps", "st_snaps"),
    ),
    "weekly_rosters": Source(
        "weekly_rosters", "weekly_rosters", "roster_weekly_{season}.csv", True, NFLVERSE_ATTRIBUTION,
        ("season", "team", "position", "status", "gsis_id", "pfr_id", "sleeper_id", "week", "game_type"),
    ),
    "players": Source(
        "players", "players", "players.csv.gz", False, NFLVERSE_ATTRIBUTION,
        ("gsis_id", "display_name", "pfr_id", "position"),
    ),
    "schedules": Source(
        "schedules", "schedules", "games.csv.gz", False, NFLVERSE_ATTRIBUTION,
        ("game_id", "season", "game_type", "week", "gameday", "gametime", "away_team", "away_score",
         "home_team", "home_score"),
    ),
}


def asset_name(source: Source, season: int | None) -> str:
    return source.pattern.format(season=season) if source.per_season else source.pattern


def local_path(source: Source, season: int | None, cache_dir: Path = CACHE_DIR) -> Path:
    return cache_dir / source.tag / asset_name(source, season)


def needed(seasons: list[int], *, charted: bool = True) -> list[tuple[Source, int | None]]:
    out = []
    for key, src in SOURCES.items():
        if key == "ftn_charting" and not charted:
            continue
        if src.per_season:
            out.extend((src, s) for s in seasons)
        else:
            out.append((src, None))
    return out
