"""Standings, all-play, median game and playoff seeding from Worst Ball results only.

Inputs are plain result rows that Worst Ball computed; nothing here reads
Sleeper points or Sleeper's standings. Scores are exact Decimals and may be
negative. Higher Worst Ball score wins.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

ZERO = Decimal(0)


@dataclass(frozen=True)
class GameResult:
    week: int
    team: str
    opponent: str | None      # None for a bye or an unpaired team
    points: Decimal
    opponent_points: Decimal | None
    kind: str = "regular"     # regular | playoff
    forced_result: str | None = None   # set when a lineup-validity rule (forfeit) decided it
    forfeit: bool = False              # a forfeited lineup loses every comparison (all-play, median)


@dataclass
class Record:
    team: str
    wins: int = 0
    losses: int = 0
    ties: int = 0
    points_for: Decimal = ZERO
    points_against: Decimal = ZERO
    all_play_wins: int = 0
    all_play_losses: int = 0
    all_play_ties: int = 0
    median_wins: int = 0
    median_losses: int = 0
    median_ties: int = 0
    results: list = field(default_factory=list)   # "W" | "L" | "T" in week order (H2H + median games)

    @property
    def games(self) -> int:
        return self.wins + self.losses + self.ties

    @property
    def win_pct(self) -> Decimal:
        g = self.games
        return (Decimal(self.wins) + Decimal(self.ties) / 2) / g if g else ZERO

    @property
    def streak(self) -> str:
        if not self.results:
            return ""
        last = self.results[-1]
        n = 0
        for r in reversed(self.results):
            if r != last:
                break
            n += 1
        return f"{last}{n}"


def outcome(a: Decimal, b: Decimal) -> str:
    return "W" if a > b else "L" if a < b else "T"


def _versus(a: GameResult, b: GameResult) -> str:
    if a.forfeit:
        return "L"
    if b.forfeit:
        return "W"
    return outcome(a.points, b.points)


def week_median(scores: list[Decimal]) -> Decimal:
    s = sorted(scores)
    n = len(s)
    if not n:
        raise ValueError("no scores")
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def compute_standings(results: list[GameResult], *, median_game: bool = False,
                      teams: list[str] | None = None) -> dict[str, Record]:
    """Regular-season records. Each team-week appears once in `results`."""
    regular = [r for r in results if r.kind == "regular"]
    seen = set()
    for r in regular:
        if (r.week, r.team) in seen:
            raise ValueError(f"duplicate result for {r.team} in week {r.week}")
        seen.add((r.week, r.team))
    records = {t: Record(t) for t in (teams or [])}
    for r in regular:
        records.setdefault(r.team, Record(r.team))
    for week in sorted({r.week for r in regular}):
        rows = sorted((r for r in regular if r.week == week), key=lambda r: r.team)
        scores = [r.points for r in rows]
        med = week_median(scores) if median_game else None
        for r in rows:
            rec = records[r.team]
            rec.points_for += r.points
            if r.opponent is not None:
                if r.opponent_points is None:
                    raise ValueError(f"{r.team} week {week}: opponent without points")
                rec.points_against += r.opponent_points
                o = r.forced_result or outcome(r.points, r.opponent_points)
                rec.wins += o == "W"
                rec.losses += o == "L"
                rec.ties += o == "T"
                rec.results.append(o)
            for other in rows:
                if other.team == r.team:
                    continue
                o = _versus(r, other)
                rec.all_play_wins += o == "W"
                rec.all_play_losses += o == "L"
                rec.all_play_ties += o == "T"
            if med is not None:
                o = "L" if r.forfeit else outcome(r.points, med)
                rec.median_wins += o == "W"
                rec.median_losses += o == "L"
                rec.median_ties += o == "T"
                # the median game counts as a real game in the record
                rec.wins += o == "W"
                rec.losses += o == "L"
                rec.ties += o == "T"
                rec.results.append(o)
    return records


def seed_order(records: dict[str, Record]) -> list[str]:
    """Win pct, then points for, then all-play wins, then team key (stable, documented)."""
    return sorted(records, key=lambda t: (-records[t].win_pct, -records[t].points_for,
                                          -records[t].all_play_wins, _team_key(t)))


def _team_key(t: str) -> tuple:
    # roster ids compare as numbers ("2" before "10"); names as text
    return (0, int(t), "") if str(t).isdigit() else (1, 0, str(t))


@dataclass(frozen=True)
class PlayoffGame:
    round: int
    high_seed: int
    low_seed: int | None      # None = bye
    winner_seed: int | None   # None until scored


def bracket_order(size: int) -> list[int]:
    """Standard bracket placement: 8 -> [1, 8, 4, 5, 2, 7, 3, 6]."""
    order = [1]
    while len(order) < size:
        m = 2 * len(order)
        order = [x for s in order for x in (s, m + 1 - s)]
    return order


def playoff_bracket(playoff_teams: int, round_scores: list[dict] | None = None,
                    reseed: bool = False) -> list[PlayoffGame]:
    """Single-elimination bracket by Worst Ball seed, byes to the top seeds.

    The bracket is the next power of two; seeds past `playoff_teams` are byes
    (six teams -> seeds 1 and 2 rest in round 1). Fixed bracket by default:
    1 meets the 4/5 winner, 2 meets the 3/6 winner. With `reseed`, every
    round after the first pairs the best remaining seed with the worst.

    `round_scores[i]` maps seed -> Worst Ball score in playoff round i+1.
    A tie goes to the higher seed. Rounds without scores stay undecided.
    """
    if playoff_teams < 2:
        raise ValueError("a bracket needs at least two teams")
    size = 1
    while size < playoff_teams:
        size *= 2
    slots = [s if s <= playoff_teams else None for s in bracket_order(size)]
    games: list[PlayoffGame] = []
    round_scores = round_scores or []
    rnd = 0
    while len(slots) > 1:
        rnd += 1
        scores = round_scores[rnd - 1] if rnd - 1 < len(round_scores) else None
        if reseed and rnd > 1:
            alive = sorted(s for s in slots if s is not None)
            slots = [x for i in range(len(alive) // 2) for x in (alive[i], alive[-1 - i])]
        nxt = []
        for a, b in zip(slots[0::2], slots[1::2]):
            if a is None or b is None:
                hi = a if b is None else b
                games.append(PlayoffGame(rnd, hi, None, hi))
                nxt.append(hi)
                continue
            hi, lo = min(a, b), max(a, b)
            win = None
            if scores is not None and hi in scores and lo in scores:
                win = lo if scores[lo] > scores[hi] else hi
            games.append(PlayoffGame(rnd, hi, lo, win))
            nxt.append(win)
        if any(w is None for w in nxt):
            break
        slots = nxt
    return games
