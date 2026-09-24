"""What happened to this team in the game that just finished.

Twenty-two team pages, and one of them named a game result. The page
answers "how am I doing" three times -- current position, playoff outlook,
form -- and "what happened" never, which is the question a manager arrives
with on a Tuesday. The only trace of a finished game was a two-cell
Performance table about three thousand pixels down.

Everything here comes from the completed-week primitives the last two
tranches fixed: `week_states` decides whether a week is over, and the
median game is counted where the league plays one, so Disco reads 2-0 and
The Surfeit reads 1-0 from the same code.

Deliberately not an analytics card. Result, opponent, score, margin, the
two league-wide facts that put the score in context, and the one line a
manager cannot get from Sleeper -- what the bench would have scored.
"""
from __future__ import annotations

import statistics

from leaguepage.config import League
from leaguepage.matchup_analysis import COMPLETE, median_game, week_states
from leaguepage.storage import Storage
from leaguepage.weekly_awards import best_bench_swap


def last_complete_week(storage: Storage, league_id: str, through: int) -> int | None:
    states = week_states(storage, league_id, max(through, 1))
    done = [wk for wk, st in states.items() if st == COMPLETE]
    return max(done) if done else None


def build(storage: Storage, league: League, week: int, names: dict[int, str],
          slugs: dict[int, str], *, slots: list[str] | None = None) -> dict[int, dict]:
    """roster_id -> the Last Week block, for the newest finished week.

    An empty dict when no week has finished. A week in progress is never
    this: a half-played Sunday is not a result, and saying so is the whole
    point of the week-state predicate.
    """
    wk = last_complete_week(storage, league.league_id, week)
    if wk is None:
        return {}
    rows = [r for r in storage.get_matchups(league.league_id, wk)
            if r.get("matchup_id") is not None]
    if not rows:
        return {}

    by_mid: dict[int, list[dict]] = {}
    for r in rows:
        by_mid.setdefault(r["matchup_id"], []).append(r)
    pairs = [p for p in by_mid.values() if len(p) == 2]
    if not pairs:
        return {}

    scores = sorted(float(r.get("points") or 0) for p in pairs for r in p)
    line = statistics.median(scores)
    high, low = scores[-1], scores[0]
    plays_median = median_game(storage.get_league(league.league_id) or {})

    out: dict[int, dict] = {}
    for pair in pairs:
        for me, them in ((pair[0], pair[1]), (pair[1], pair[0])):
            rid = me["roster_id"]
            mine = float(me.get("points") or 0)
            theirs = float(them.get("points") or 0)
            margin = round(abs(mine - theirs), 2)
            result = "W" if mine > theirs else "L" if mine < theirs else "T"

            context = []
            if mine == high:
                context.append("the highest score in the league that week")
            elif mine == low:
                context.append("the lowest score in the league that week")
            if plays_median:
                # On a league with a median game this is not colour, it is
                # half the week's result.
                med = ("beat the median too" if mine > line
                       else "lost the median" if mine < line else "tied the median")
                context.append(f"{med} ({line:g})")
            elif mine > line:
                context.append(f"above the week's median of {line:g}")
            else:
                context.append(f"below the week's median of {line:g}")

            # The line Sleeper does not put in front of you: the difference
            # between being beaten and beating yourself. One swap, not a
            # theoretical optimum -- `best_bench_swap` is the existing
            # primitive and it already refuses to shame a manager over a
            # kicker he had no choice about starting.
            bench = None
            if slots:
                swap = best_bench_swap(storage, slots, me)
                if swap and swap.get("delta", 0) > 0.01:
                    d = round(swap["delta"], 2)
                    bench = (f"{swap['benched']} on the bench outscored "
                             f"{swap['started']} by {d:g}"
                             + (", which would have won it"
                                if result == "L" and d > margin else ""))
            out[rid] = {
                "week": wk,
                "result": result,
                "score": f"{mine:g} – {theirs:g}",
                "points": round(mine, 2),
                "margin": margin,
                "opponent": names.get(them["roster_id"]) or f"Roster {them['roster_id']}",
                "opponent_slug": slugs.get(them["roster_id"]),
                "context": context,
                "bench": bench,
                "median_league": plays_median,
            }
    return out
