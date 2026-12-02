"""Lineup monotonicity: adding an eligible player must never lower the best
lineup, and removing one must never raise it. points_first guarantees this;
filled_first (the tranche-1 rule the Surfeit shadow league keeps) does not."""
from __future__ import annotations

import itertools
from decimal import Decimal

import pytest

from leaguepage.worstball import lineup as lu

D = Decimal
ELIG = {"QB": ("QB",), "RB": ("RB",), "WR": ("WR",), "TE": ("TE",), "FLEX": ("RB", "WR", "TE"),
        "SUPER_FLEX": ("QB", "RB", "WR", "TE")}
# real 2026 week-1 policy-C vacancy values for the two slots of the counterexample
TE_FLEX_COSTS = {"TE": D("-21.46"), "FLEX": D("-33.45")}


def total(slots, cands, costs, objective):
    lineup = lu.optimal_lineup(slots, cands, ELIG, vacancy_points=costs, objective=objective)
    return lineup.points + sum((costs[slots[i]] for i in lineup.vacancies), D(0))


def test_filled_first_counterexample_is_reproduced():
    te = lu.Candidate("te", ("TE",), D("-5.00"))
    rb = lu.Candidate("rb", ("RB",), D("-25.00"))     # above the week's worst RB, so policy C allows him
    slots = ("TE", "FLEX")
    assert total(slots, [te], TE_FLEX_COSTS, lu.FILLED_FIRST) == D("-26.46")
    assert total(slots, [te, rb], TE_FLEX_COSTS, lu.FILLED_FIRST) == D("-30.00")   # adding a player cost 3.54


def test_points_first_fixes_the_counterexample():
    te = lu.Candidate("te", ("TE",), D("-5.00"))
    rb = lu.Candidate("rb", ("RB",), D("-25.00"))
    slots = ("TE", "FLEX")
    assert total(slots, [te], TE_FLEX_COSTS, lu.POINTS_FIRST) == D("-26.46")
    assert total(slots, [te, rb], TE_FLEX_COSTS, lu.POINTS_FIRST) == D("-26.46")


def test_points_first_still_fills_a_slot_when_the_start_beats_the_vacancy():
    rb = lu.Candidate("rb", ("RB",), D("-25.00"))
    got = lu.optimal_lineup(("RB",), [rb], ELIG, vacancy_points={"RB": D("-31.45")}, objective=lu.POINTS_FIRST)
    assert got.starters == ("rb",)
    # equal points: ties go to more filled slots
    tie = lu.optimal_lineup(("RB",), [lu.Candidate("rb", ("RB",), D("-31.45"))], ELIG,
                            vacancy_points={"RB": D("-31.45")}, objective=lu.POINTS_FIRST)
    assert tie.starters == ("rb",)


STRUCTURES = [("TE", "FLEX"), ("RB", "FLEX"), ("RB", "WR", "FLEX"), ("RB", "TE", "FLEX"), ("WR", "TE", "FLEX"),
              ("QB", "SUPER_FLEX")]
POSITIONS = [("RB",), ("WR",), ("TE",), ("QB",), ("RB", "WR"), ("WR", "TE")]
SCORES = [D(-30), D(-20), D(-8), D(6)]
COST_SETS = [{"QB": D(-25), "RB": D(-31), "WR": D(-25), "TE": D(-19), "FLEX": D(-32), "SUPER_FLEX": D(-32)},
             {"QB": D(-10), "RB": D(-5), "WR": D(-22), "TE": D(-28), "FLEX": D(-12), "SUPER_FLEX": D(-40)}]


def rosters(max_size=3):
    pool = [lu.Candidate(f"p{i}{j}", pos, sc) for i, pos in enumerate(POSITIONS) for j, sc in enumerate(SCORES)]
    for n in range(1, max_size + 1):
        yield from itertools.combinations(pool, n)


@pytest.mark.parametrize("slots", STRUCTURES)
def test_points_first_is_monotone_exhaustively(slots):
    checked = 0
    for costs in COST_SETS:
        for roster in rosters():
            full = total(slots, list(roster), costs, lu.POINTS_FIRST)
            for drop in range(len(roster)):
                fewer = [c for k, c in enumerate(roster) if k != drop]
                assert total(slots, fewer, costs, lu.POINTS_FIRST) <= full, (slots, roster, drop)
                checked += 1
    assert checked > 1000


def test_unknown_objective_is_refused():
    with pytest.raises(lu.LineupError):
        lu.optimal_lineup(("RB",), [], ELIG, objective="vibes")


def test_points_first_never_prefers_a_forfeit_to_a_bad_start():
    from leaguepage.worstball import eligibility as el
    from leaguepage.worstball import rules
    from leaguepage.worstball import stats as st
    from leaguepage.worstball import weekly as wk
    rs = rules.load_ruleset("balanced_v0.2")
    line = st.make_line(st.PLAYER, "00-X", dict(rush_attempts=20, rush_yards=150, rush_tds=3), game_id="g")
    team = {"p": wk.PlayerWeek("p", "Runner", ("RB",), "T", line, el.Participation(el.PLAYED, "fixture", 30))}
    pool = {"RB": (D("-20"), "x")}          # vacancy -22 would be cheaper than his -34.00
    for policy, expect_start in (("D", True), ("C", False)):
        w = wk.compute_week(1, {1: team}, [], rs, "CORE", ("RB",), {"RB": ("RB",)},
                            {"policy": policy, "margin": "2.00"}, pool, objective=lu.POINTS_FIRST)
        t = w.teams[1]
        assert (t.lineup.starters == ("p",)) is expect_start, policy
        if expect_start:
            assert t.forfeit is False
        else:
            assert t.total == D("-22.00")
