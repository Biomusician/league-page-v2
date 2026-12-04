"""The normalized statistic contract Worst Ball scores from.

One `StatLine` per player-game or DST team-game. Every value carries a status,
so a scorer can tell a real zero from a stat the source has not delivered.
Statuses:

    OK                   the value is known; 0 means the event did not happen
    NULL                 the source row exists but this field is empty
    NOT_APPLICABLE       the stat does not exist under this data profile
    NOT_YET_AVAILABLE    the source has not published it yet (late charting)
    INVALID              the source value failed validation
    COVERAGE_INCOMPLETE  the source covers only part of this game

Only OK values ever produce points. Anything else scores 0 for that rule AND
marks the whole line incomplete, so a missing stat can lower a provisional
score but can never finalize one.
"""
from __future__ import annotations

from dataclasses import dataclass, field

OK = "OK"
NULL = "NULL"
NOT_APPLICABLE = "NOT_APPLICABLE"
NOT_YET_AVAILABLE = "NOT_YET_AVAILABLE"
INVALID = "INVALID"
COVERAGE_INCOMPLETE = "COVERAGE_INCOMPLETE"
STATUSES = (OK, NULL, NOT_APPLICABLE, NOT_YET_AVAILABLE, INVALID, COVERAGE_INCOMPLETE)

# Worse statuses win when a derived stat combines two inputs.
_STATUS_RANK = {OK: 0, NOT_APPLICABLE: 1, NOT_YET_AVAILABLE: 2, COVERAGE_INCOMPLETE: 3, NULL: 4, INVALID: 5}

PLAYER = "player"
DST = "dst"

# Base stats each entity type carries. Yards may be negative; everything
# else is a non-negative count.
PLAYER_STATS = (
    "pass_attempts", "pass_completions", "pass_yards", "pass_interceptions",
    "sacks_taken", "pass_tds",
    "rush_attempts", "rush_yards", "rush_tds",          # kneel-downs excluded
    "targets", "receptions", "rec_yards", "rec_tds", "drops",
    "fumbles", "fumbles_lost", "two_pt_conversions", "return_tds",
    "fg_made", "fg_missed_0_29", "fg_missed_30_39", "fg_missed_40_49",
    "fg_missed_50_59", "fg_missed_60_plus", "fg_blocked",
    "xp_made", "xp_missed", "xp_blocked",
    # tranche 5: made field goals by distance (CORE; they sum to fg_made)
    "fg_made_0_29", "fg_made_30_39", "fg_made_40_49", "fg_made_50_59", "fg_made_60_plus",
    # tranche 5: FTN-charted split of uncaught targets. With drops, these
    # partition targets_without_reception exactly when a game is charted:
    # a drop, else a ball FTN marks uncatchable, else a catchable ball not caught
    "uncatchable_targets", "catchable_misses",
)
DST_STATS = (
    "points_allowed", "net_yards_allowed", "games_played",
    "def_sacks", "def_interceptions", "def_fumble_recoveries", "def_safeties",
    "def_blocked_kicks", "def_tds", "st_tds", "def_conversion_returns",
)
SIGNED_STATS = frozenset({"pass_yards", "rush_yards", "rec_yards", "net_yards_allowed"})

# Derived stats: name -> (minuend, subtrahend, human derivation).
DERIVED = {
    "pass_incompletions": ("pass_attempts", "pass_completions", "pass attempts - completions"),
    "targets_without_reception": ("targets", "receptions", "targets - receptions"),
}

ALL_STATS = {PLAYER: PLAYER_STATS, DST: DST_STATS}


@dataclass(frozen=True)
class StatLine:
    season: int
    week: int
    season_type: str
    game_id: str
    entity_type: str            # PLAYER or DST
    entity_id: str              # GSIS id for players, team abbreviation for DST
    team: str                   # NFL team at game time
    opponent: str
    values: dict = field(default_factory=dict)    # stat -> int | None
    status: dict = field(default_factory=dict)    # stat -> status (default OK, or NULL when None)
    source: dict = field(default_factory=dict)    # revision, timestamp, fingerprint, attribution, fields
    name: str = ""              # public display name (NFL player name or team)
    position: str = ""

    def key(self) -> tuple:
        return (self.season, self.season_type, self.week, self.game_id, self.entity_type, self.entity_id)


def make_line(entity_type: str, entity_id: str, values: dict | None = None, *, status: dict | None = None,
              season: int = 2026, week: int = 1, season_type: str = "REG", game_id: str = "",
              team: str = "", opponent: str = "", name: str = "", position: str = "",
              source: dict | None = None) -> StatLine:
    """A line where every stat not given is a known zero.

    For fixtures and the scoring lab: "no unlisted scoring events" means
    exactly this. Real data goes through nfl_stats.normalize, which never
    zero-fills a stat the source did not report.
    """
    full = {s: 0 for s in ALL_STATS[entity_type]}
    if entity_type == DST:
        full["games_played"] = 1
    full.update(values or {})
    given = values or {}
    if entity_type == PLAYER:
        # Tranche-5 stats a fixture leaves out are filled consistently, so the
        # rest of the line stays valid: uncaught targets that are neither a
        # drop nor listed otherwise count as uncatchable (FTN's commonest
        # class), and made field goals with no distance count as 30-39 yards.
        if "uncatchable_targets" not in given:
            rest = (full["targets"] - full["receptions"] - full["drops"]
                    - full["catchable_misses"])
            full["uncatchable_targets"] = max(rest, 0)
        made = ("fg_made_0_29", "fg_made_30_39", "fg_made_40_49", "fg_made_50_59", "fg_made_60_plus")
        if not any(m in given for m in made):
            full["fg_made_30_39"] = full["fg_made"]
    return StatLine(season=season, week=week, season_type=season_type,
                    game_id=game_id or f"{season}_{week:02d}_FIXTURE",
                    entity_type=entity_type, entity_id=entity_id, team=team, opponent=opponent,
                    values=full, status=dict(status or {}), source=dict(source or {}),
                    name=name or entity_id, position=position)


def stat_status(line: StatLine, stat: str) -> str:
    if stat in line.status:
        return line.status[stat]
    if stat not in line.values or line.values[stat] is None:
        return NULL
    return OK


def stat_value(line: StatLine, stat: str) -> tuple[int | None, str]:
    """(value, status) for a base or derived stat. Value is None unless status is OK."""
    if stat in DERIVED:
        a, b, _ = DERIVED[stat]
        (va, sa), (vb, sb) = stat_value(line, a), stat_value(line, b)
        worst = max((sa, sb), key=_STATUS_RANK.__getitem__)
        if worst != OK:
            return None, worst
        return va - vb, OK
    status = stat_status(line, stat)
    if status != OK:
        return None, status
    return line.values[stat], OK


def evidence_for(line: StatLine, stat: str) -> str:
    """Where a value came from: the source field map plus the line's fingerprint."""
    fields = line.source.get("fields", {})
    if stat in DERIVED:
        a, b, how = DERIVED[stat]
        src = f"{how} [{fields.get(a, a)}; {fields.get(b, b)}]"
    else:
        src = fields.get(stat, stat)
    fp = line.source.get("fingerprint", "")
    return f"{src} @ {fp[:12]}" if fp else src


def validate(line: StatLine) -> list[str]:
    """Problems that make the line unusable. Empty list means valid.

    Catches impossible counts (more completions than attempts, a lost fumble
    without a fumble, yards with no catch) and wrong types. A value that is
    not OK is skipped: its status already keeps the line from finalizing.
    """
    problems: list[str] = []
    if line.entity_type not in ALL_STATS:
        return [f"unknown entity type {line.entity_type!r}"]
    known = set(ALL_STATS[line.entity_type])
    for stat in line.values:
        if stat not in known:
            problems.append(f"unknown stat {stat!r} for {line.entity_type}")
    for stat, status in line.status.items():
        if status not in STATUSES:
            problems.append(f"{stat}: unknown status {status!r}")
        elif status == INVALID:
            # a corrupt source value is not "late": the line cannot be scored
            problems.append(f"{stat}: source value failed validation")

    def v(stat):
        value, status = stat_value(line, stat)
        return value if status == OK else None

    for stat in ALL_STATS[line.entity_type]:
        value = v(stat)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            problems.append(f"{stat}: {value!r} is not an integer")
            continue
        if stat not in SIGNED_STATS and value < 0:
            problems.append(f"{stat}: negative count {value}")
    if problems:
        return problems

    def at_most(small, big, why):
        a, b = v(small), v(big)
        if a is not None and b is not None and a > b:
            problems.append(f"{small} ({a}) exceeds {big} ({b}): {why}")

    def zero_unless(yards, count):
        y, c = v(yards), v(count)
        if y is not None and c is not None and c == 0 and y != 0:
            problems.append(f"{yards} is {y} with zero {count}")

    if line.entity_type == PLAYER:
        at_most("pass_completions", "pass_attempts", "completions are attempts")
        at_most("pass_tds", "pass_completions", "a TD pass is a completion")
        at_most("pass_interceptions", "pass_incompletions", "an interception is not a completion")
        at_most("receptions", "targets", "a reception is a target")
        # No rec_tds <= receptions or rec_yards-needs-a-catch check: nflverse
        # credits a lateral's yards and TD to the lateral receiver without a
        # reception (5 real 2026 lines). Rushing yards likewise on laterals.
        at_most("drops", "targets_without_reception", "a drop is an incompletion")
        parts = [v(s) for s in ("drops", "uncatchable_targets", "catchable_misses")]
        uncaught = v("targets_without_reception")
        if None not in parts and uncaught is not None and sum(parts) != uncaught:
            problems.append(f"drops + uncatchable + catchable misses ({sum(parts)}) != uncaught targets ({uncaught})")
        made = [v(s) for s in ("fg_made_0_29", "fg_made_30_39", "fg_made_40_49", "fg_made_50_59", "fg_made_60_plus")]
        total = v("fg_made")
        if None not in made and total is not None and sum(made) != total:
            problems.append(f"made field goals by distance ({sum(made)}) != fg_made ({total})")
        at_most("fumbles_lost", "fumbles", "a lost fumble is a fumble")
        zero_unless("pass_yards", "pass_completions")
    else:
        gp = v("games_played")
        if gp is not None and gp != 1:
            problems.append(f"games_played is {gp}; a DST line is one game")
    return problems
