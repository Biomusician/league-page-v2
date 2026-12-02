"""What an unfillable lineup slot costs. Four candidate policies (brief section 20).

A  FIXED        one negative score for any empty slot
B  POSITIONAL   a fixed penalty per slot type, calibrated from history
C  DYNAMIC      this week's worst score among real starters eligible for the
                slot, minus a margin -- always strictly worse than starting
                anyone who actually played as a starter
D  FORFEIT      the slot takes policy C's value AND the team cannot win the
                week (a lineup-validity rule)
G  GROUP C      policy C computed once per GROUP of slots that share eligible
                positions (RB, WR, TE and FLEX form one group; QB, K and DST
                are their own): every slot in a group gets the same value,
                2.00 below the worst score of anyone who played at any of the
                group's positions. Tranche-3 Specialist B proved that with one
                value per group, below every eligible score, the points_first
                lineup never leaves a fillable slot empty and equals the
                filled_first lineup (an augmenting path changes the total by
                s - v >= 0). Per-slot C does not have that property: a TE in
                FLEX beside a milder TE vacancy can beat starting a bad RB.

C's minimum is over EVERY player who PLAYED at the slot's positions that
week (not only the usage pool; see starter_pool_minimums). The penalty is
computed from the same scored lines the week uses, so it is reproducible
and explainable ("worst RB who played this week scored -11.35; vacancy =
-13.35").

Under the filled_first lineup objective a vacancy only happens when no
eligible player exists; under points_first (lineup.py) a slot also stays
empty when the only start available costs more than the vacancy it removes. None of these is approved; the
league config names the one a prototype uses and labels it EXPERIMENTAL.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from leaguepage.worstball import stats as st

POOL_SIZES = {"QB": 32, "RB": 48, "WR": 72, "TE": 36}


@dataclass(frozen=True)
class VacancyRule:
    slot: str
    points: Decimal
    forfeit: bool
    explanation: str


def usage(line: st.StatLine, position: str) -> int:
    def v(s):
        val, status = st.stat_value(line, s)
        return val if status == st.OK and val else 0
    if position == "QB":
        return v("pass_attempts") + v("sacks_taken") + v("rush_attempts")
    if position == "RB":
        return v("rush_attempts") + v("targets")
    return v("targets")


def starter_pool_minimums(scored: list[tuple], positions: tuple = ("QB", "RB", "WR", "TE", "K", "DEF")) -> dict:
    """scored: [(position, StatLine, total Decimal, played: bool)] for every NFL
    player-game and DST-game of the week. Returns position -> (min score, who).

    The minimum is over EVERY player who played at the position, not only the
    usage pool: otherwise a forced start by a non-pool player (Taysom Hill as
    a TE scored -40.34 in 2022 week 5 against a pool-based vacancy of -32.25)
    could score below an empty slot (critic 2). The pool still defines "real
    starters" for calibration."""
    out = {}
    for pos in positions:
        rows = [(line, total) for p, line, total, played in scored if p == pos and played and total is not None]
        if rows:
            line, total = min(rows, key=lambda r: (r[1], r[0].entity_id))
            out[pos] = (total, f"{line.name} ({line.team}) {total}")
    return out


def slot_groups(slot_eligibility: dict, player_positions=()) -> dict:
    """slot -> every position reachable through slots that share a position
    (connected components of the slot/position eligibility graph).

    player_positions: the position sets of the week's eligible players. A
    player eligible at positions in two groups (a QB/TE) joins them: without
    that, he faces a different vacancy value depending on the slot he fills
    and the group-C guarantee fails (tranche-3 critic 1). Only real slots are
    returned."""
    groups = {s: set(p) for s, p in slot_eligibility.items()}
    for i, ps in enumerate(sorted({tuple(sorted(x)) for x in player_positions if len(set(x)) > 1})):
        groups[("player", i)] = set(ps)
    changed = True
    while changed:
        changed = False
        for a in groups:
            for b in groups:
                if groups[a] & groups[b] and groups[a] != groups[b]:
                    merged = groups[a] | groups[b]
                    groups[a], groups[b] = merged, set(merged)
                    changed = True
    return {s: tuple(sorted(p)) for s, p in groups.items() if s in slot_eligibility}


def guard_rules(rules: dict, slot_positions: dict, policy: dict, eligible: list) -> dict:
    """Policies C, D and G promise an empty slot is worse than any start a
    manager could have made. Their minimum comes from nflverse positions, but
    eligibility is Sleeper's: a player Sleeper lists as a WR whose game lines
    say CB (Travis Hunter, 2026) never enters the WR minimum, and a fallback
    value is tied to no score at all. So: no slot may be milder than (the
    lowest score of any eligible rostered player who can fill it) - margin.

    eligible: [(name, positions, total)] for every eligible player on any
    roster in the league this week. Returns the same rules, a few lowered.
    This makes the value depend on league rosters, but only when it binds,
    which the rule's explanation then says."""
    kind = policy.get("policy", "C")
    if kind not in ("C", "D", "G"):
        return rules
    margin = Decimal(policy.get("margin", "2.00"))
    out = dict(rules)
    for slot, rule in rules.items():
        fits = [(total, name) for name, positions, total in eligible
                if total is not None and set(positions) & set(slot_positions[slot])]
        if not fits:
            continue
        low, who = min(fits)
        if rule.points > low - margin:
            out[slot] = VacancyRule(slot, low - margin, rule.forfeit,
                                    f"empty {slot}: {who} (rostered, eligible here) scored {low}, below the "
                                    f"NFL-wide minimum for {'/'.join(slot_positions[slot])}; vacancy is that minus "
                                    f"{margin}")
    return out


def vacancy_rule(slot: str, slot_positions: tuple, policy: dict, pool_minimums: dict) -> VacancyRule:
    kind = policy.get("policy", "C")
    if kind == "G":
        # the caller passes the slot's whole group (slot_groups); otherwise identical to C
        kind = "C"
    if kind == "A":
        pts = Decimal(policy["penalty"])
        return VacancyRule(slot, pts, False, f"fixed vacancy penalty {pts}")
    if kind == "B":
        pts = min(Decimal(policy["penalties"][p]) for p in slot_positions if p in policy["penalties"])
        return VacancyRule(slot, pts, False, f"{slot} vacancy penalty {pts} (calibrated)")
    if kind in ("C", "D"):
        margin = Decimal(policy.get("margin", "2.00"))
        known = [(pool_minimums[p][0], pool_minimums[p][1]) for p in slot_positions if p in pool_minimums]
        if not known:
            # No starter played at this position this week: fall back to a fixed floor.
            pts = Decimal(policy.get("fallback", "-15.00"))
            return VacancyRule(slot, pts, kind == "D", f"no {slot} starter scored this week; fallback {pts}")
        worst, who = min(known, key=lambda k: k[0])
        pts = worst - margin
        return VacancyRule(slot, pts, kind == "D",
                           f"empty {slot}: scored as the worst real NFL starter at {'/'.join(slot_positions)} "
                           f"this week ({who}, among everyone who played) minus {margin}")
    raise ValueError(f"unknown vacancy policy {kind!r}")
