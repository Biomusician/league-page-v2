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
    # The pool's -20 minimum misses him (in production: a Sleeper RB whose game
    # lines carry another NFL position). Unguarded, vacancy -22 would be
    # cheaper than his -34.00; the guard lowers it to -36.00, so he starts
    # under C too, and D never forfeits.
    pool = {"RB": (D("-20"), "x")}
    for policy in ("D", "C"):
        w = wk.compute_week(1, {1: team}, [], rs, "CORE", ("RB",), {"RB": ("RB",)},
                            {"policy": policy, "margin": "2.00"}, pool, objective=lu.POINTS_FIRST)
        t = w.teams[1]
        assert t.lineup.starters == ("p",), policy
        assert t.forfeit is False
        assert w.vacancy_rules["RB"].points == t.total - D("2.00")
        assert "Runner (rostered, eligible here)" in w.vacancy_rules["RB"].explanation


def test_slot_groups_join_rb_wr_te_flex_and_leave_qb_k_dst_alone():
    from leaguepage.worstball import vacancy as vc
    g = vc.slot_groups({"QB": ("QB",), "RB": ("RB",), "WR": ("WR",), "TE": ("TE",), "FLEX": ("RB", "WR", "TE"),
                        "K": ("K",), "DST": ("DEF",)})
    assert g["TE"] == g["FLEX"] == g["RB"] == ("RB", "TE", "WR")
    assert g["QB"] == ("QB",) and g["DST"] == ("DEF",)


def test_group_c_never_leaves_a_fillable_slot_empty_in_the_official_flex_case():
    """Specialist B's minimal official case: under per-slot C, points_first leaves TE
    empty (TE plays FLEX) and benches a -25.00 RB; under group C it starts him."""
    from leaguepage.worstball import eligibility as el
    from leaguepage.worstball import rules
    from leaguepage.worstball import stats as st
    from leaguepage.worstball import weekly as wk
    rs = rules.load_ruleset("balanced_v0.2")

    def pw(pid, pos, **stats):
        line = st.make_line(st.PLAYER, f"00-{pid}", stats, game_id="g")
        return wk.PlayerWeek(pid, pid, (pos,), "T", line, el.Participation(el.PLAYED, "fixture", 30))

    roster = {"te": pw("te", "TE", targets=2, receptions=0),                       # +2.50
              "rb": pw("rb", "RB", rush_attempts=0, rush_yards=125)}             # -25.00
    slots, elig = ("TE", "FLEX"), {"TE": ("TE",), "FLEX": ("RB", "WR", "TE")}
    pool = {"TE": (D("-19.46"), "x"), "RB": (D("-31.45"), "x"), "WR": (D("-20.00"), "x")}
    per_slot = wk.compute_week(1, {1: roster}, [], rs, "CORE", slots, elig, {"policy": "C", "margin": "2.00"}, pool,
                               objective=lu.POINTS_FIRST).teams[1]
    group = wk.compute_week(1, {1: roster}, [], rs, "CORE", slots, elig, {"policy": "G", "margin": "2.00"}, pool,
                            objective=lu.POINTS_FIRST).teams[1]
    assert per_slot.lineup.vacancies and "rb" not in per_slot.lineup.starters
    assert not group.lineup.vacancies and set(group.lineup.starters) == {"te", "rb"}
    filled = wk.compute_week(1, {1: roster}, [], rs, "CORE", slots, elig, {"policy": "G", "margin": "2.00"}, pool,
                             objective=lu.FILLED_FIRST).teams[1]
    assert filled.lineup.starters == group.lineup.starters and filled.total == group.total


@pytest.mark.parametrize("slots", [("TE", "FLEX"), ("RB", "WR", "FLEX"), ("RB", "TE", "FLEX"), ("WR", "TE", "FLEX")])
def test_with_one_value_per_group_points_first_equals_filled_first(slots):
    """B's proposition P2 on exhaustive fixtures: one vacancy below every score -> same lineup."""
    v = D(-40)
    for roster in rosters():
        cands = [c for c in roster if set(c.positions) <= {"RB", "WR", "TE"}]
        costs = {s: v for s in slots}
        a = lu.optimal_lineup(slots, cands, ELIG, vacancy_points=costs, objective=lu.POINTS_FIRST)
        b = lu.optimal_lineup(slots, cands, ELIG, vacancy_points=costs, objective=lu.FILLED_FIRST)
        assert a.starters == b.starters


def _pw(pid, positions, **stats):
    from leaguepage.worstball import eligibility as el
    from leaguepage.worstball import stats as st
    from leaguepage.worstball import weekly as wk
    line = st.make_line(st.PLAYER, f"00-{pid}", stats, game_id="g")
    return wk.PlayerWeek(pid, pid, tuple(positions), "T", line, el.Participation(el.PLAYED, "fixture", 30))


def test_group_c_holds_for_a_player_whose_nfl_position_is_not_his_fantasy_one():
    """Critic 1: a Sleeper WR whose lines say CB (Travis Hunter) never entered
    the WR minimum, so a vacancy could be milder than his real start. The guard
    keeps every slot below every eligible rostered score."""
    from leaguepage.worstball import rules
    from leaguepage.worstball import weekly as wk
    rs = rules.load_ruleset("balanced_v0.2")
    roster = {"hunter": _pw("hunter", ["WR"], rush_attempts=0, receptions=1, targets=1, rec_yards=300)}
    pool = {"WR": (D("-14.30"), "x"), "RB": (D("-10.00"), "x"), "TE": (D("-8.00"), "x")}
    slots, elig = ("WR",), {"WR": ("WR",)}
    res = {}
    for obj in (lu.POINTS_FIRST, lu.FILLED_FIRST):
        w = wk.compute_week(1, {1: roster}, [], rs, "CORE", slots, elig, {"policy": "G", "margin": "2.00"}, pool,
                            objective=obj)
        res[obj] = w.teams[1]
        hunter = w.teams[1].scores["hunter"].total
        assert hunter < D("-14.30")                         # the case the pool minimum missed
        assert w.vacancy_rules["WR"].points == hunter - D("2.00")
    assert res[lu.POINTS_FIRST].lineup.starters == res[lu.FILLED_FIRST].lineup.starters == ("hunter",)


def test_group_c_joins_groups_for_a_player_eligible_in_two():
    """Critic 1's QB/TE case: with QB and TE as separate groups, points_first
    left QB empty and benched a TE who played; a dual-eligible player now
    joins the groups for the week."""
    from leaguepage.worstball import rules
    from leaguepage.worstball import vacancy as vc
    from leaguepage.worstball import weekly as wk
    rs = rules.load_ruleset("balanced_v0.2")
    assert vc.slot_groups({"QB": ("QB",), "TE": ("TE",)}, [("QB", "TE")]) == {"QB": ("QB", "TE"), "TE": ("QB", "TE")}
    assert vc.slot_groups({"QB": ("QB",), "TE": ("TE",)}, [("TE",)]) == {"QB": ("QB",), "TE": ("TE",)}
    roster = {"hill": _pw("hill", ["QB", "TE"], targets=2, receptions=0),        # +2.50
              "te": _pw("te", ["TE"], rush_attempts=0, rush_yards=125)}          # -25.00
    slots, elig = ("QB", "TE"), {"QB": ("QB",), "TE": ("TE",)}
    pool = {"QB": (D("-18.00"), "x"), "TE": (D("-48.00"), "x")}
    out = {}
    for obj in (lu.POINTS_FIRST, lu.FILLED_FIRST):
        out[obj] = wk.compute_week(1, {1: roster}, [], rs, "CORE", slots, elig, {"policy": "G", "margin": "2.00"},
                                   pool, objective=obj).teams[1]
    assert not out[lu.POINTS_FIRST].lineup.vacancies
    assert out[lu.POINTS_FIRST].lineup.starters == out[lu.FILLED_FIRST].lineup.starters

