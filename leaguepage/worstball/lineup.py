"""Exact automatic lineups: fill slots first, then maximize points, then a stable tiebreak.

The optimizer is a dynamic program over the lineup slots in their configured
order. The state is (next slot, set of players already used); the value of a
state is the best (filled slots, points) achievable from there, ties broken
by the lexicographically smallest sequence of player ids, slot by slot. Every
legal assignment is a path through that DP, so the result is the global
optimum of the lexicographic objective, not a greedy approximation; the tests
check it against brute-force enumeration.

Scores may be negative. Because filled slots dominate points, an eligible
negative scorer is always started over an empty slot -- the vacancy rule,
not the optimizer, decides what an unfillable slot costs.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

VACANT = None
# Sorts after any real player id, so a vacancy never wins a tiebreak.
_VACANT_KEY = "￿"

DEFAULT_SLOT_ELIGIBILITY = {
    "QB": ("QB",), "RB": ("RB",), "WR": ("WR",), "TE": ("TE",),
    "FLEX": ("RB", "WR", "TE"), "WRRB_FLEX": ("RB", "WR"), "REC_FLEX": ("WR", "TE"),
    "SUPER_FLEX": ("QB", "RB", "WR", "TE"), "K": ("K",), "DST": ("DEF",), "DEF": ("DEF",),
}


class LineupError(ValueError):
    pass


@dataclass(frozen=True)
class Candidate:
    player_id: str
    positions: tuple          # fantasy positions the player is eligible at, at lock
    points: Decimal


@dataclass(frozen=True)
class Lineup:
    slots: tuple              # slot names in order
    starters: tuple           # player_id or None per slot
    points: Decimal           # sum of starters' points (vacancy adjustments are separate)
    filled: int

    @property
    def vacancies(self) -> tuple:
        return tuple(i for i, p in enumerate(self.starters) if p is None)


def optimal_lineup(slots: list[str] | tuple, candidates: list[Candidate],
                   slot_eligibility: dict | None = None) -> Lineup:
    eligibility = {k: tuple(v) for k, v in (slot_eligibility or DEFAULT_SLOT_ELIGIBILITY).items()}
    slots = tuple(slots)
    for s in slots:
        if s not in eligibility:
            raise LineupError(f"no eligibility rule for slot {s!r}")
    seen: dict[str, Candidate] = {}
    for c in candidates:
        if c.player_id in seen:
            # The same player twice would be counted twice. Never guess which.
            raise LineupError(f"duplicate candidate {c.player_id!r}")
        seen[c.player_id] = c
    # Players with the same eligibility are interchangeable apart from points
    # and id, so only the best k of each class can start, where k is how many
    # slots that class can fill. Ranking by (-points, id) keeps this exact
    # under the tiebreak too: swapping a pruned player for a kept one never
    # lowers points and, on equal points, puts a smaller id in that slot.
    by_class: dict[frozenset, list[Candidate]] = {}
    for c in seen.values():
        by_class.setdefault(frozenset(c.positions), []).append(c)
    kept = []
    for cls, members in by_class.items():
        k = sum(1 for s in slots if cls & set(eligibility[s]))
        kept.extend(sorted(members, key=lambda c: (-c.points, c.player_id))[:k])
    # Stable order: ids sorted, so the tiebreak never depends on input order.
    pool = sorted(kept, key=lambda c: c.player_id)
    fits = [
        tuple(i for i, c in enumerate(pool) if set(c.positions) & set(eligibility[s]))
        for s in slots
    ]

    @lru_cache(maxsize=None)
    def best(slot_index: int, used: int) -> tuple:
        """(filled, points, id_sequence) for slots[slot_index:], given used players."""
        if slot_index == len(slots):
            return (0, Decimal(0), ())
        # Leaving the slot empty is always an option.
        f, p, seq = best(slot_index + 1, used)
        result = (f, p, (_VACANT_KEY,) + seq)
        for i in fits[slot_index]:
            bit = 1 << i
            if used & bit:
                continue
            f2, p2, seq2 = best(slot_index + 1, used | bit)
            option = (f2 + 1, p2 + pool[i].points, (pool[i].player_id,) + seq2)
            if _better(option, result):
                result = option
        return result

    filled, points, seq = best(0, 0)
    starters = tuple(None if pid == _VACANT_KEY else pid for pid in seq)
    return Lineup(slots=slots, starters=starters, points=points, filled=filled)


def _better(a: tuple, b: tuple) -> bool:
    if a[0] != b[0]:
        return a[0] > b[0]
    if a[1] != b[1]:
        return a[1] > b[1]
    return a[2] < b[2]


def eligible_slots(candidate: Candidate, slots, slot_eligibility: dict | None = None) -> list[str]:
    eligibility = slot_eligibility or DEFAULT_SLOT_ELIGIBILITY
    return [s for s in dict.fromkeys(slots) if set(candidate.positions) & set(eligibility[s])]
