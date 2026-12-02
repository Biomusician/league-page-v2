"""Participation states and vacancy policies: inactivity is never an advantage."""
from __future__ import annotations

from decimal import Decimal

import pytest

from leaguepage.worstball import eligibility as el
from leaguepage.worstball import stats as st
from leaguepage.worstball import vacancy as vc

D = Decimal


def index(snaps=None, status=None, games=("G",)):
    return el.ParticipationIndex(2026, snaps or {}, status or {}, set(games))


def line(values, stats_row=True):
    ln = st.make_line(st.PLAYER, "P", values)
    ln.source["stats_row"] = stats_row
    return ln


def part(gsis="P", game_id="G", completed=True, ln=None, idx=None, kickers=None):
    return el.player_participation(game_id=game_id, game_completed=completed, gsis=gsis, week=1, line=ln,
                                   index=idx or index(), kickers_in_game=kickers)


def test_played_with_opportunity_is_eligible():
    p = part(ln=line(dict(rush_attempts=1, rush_yards=2)), idx=index({("G", "P"): (5, 0, 0)}))
    assert p.state == el.PLAYED and el.eligible(p)


def test_inactive_bye_pending_reserve_are_never_eligible():
    assert part(idx=index(status={(1, "P"): ("INA", "T")})).state == el.INACTIVE
    assert part(game_id=None).state == el.BYE
    assert part(completed=False).state == el.PENDING
    assert part(idx=index(status={(1, "P"): ("RES", "T")})).state == el.NOT_ON_NFL_ROSTER
    assert part(idx=index(status={(1, "P"): ("ACT", "T")})).state == el.ACTIVE_DNP
    for p in (part(idx=index(status={(1, "P"): ("INA", "T")})), part(game_id=None), part(completed=False)):
        assert not el.eligible(p)


def test_kneel_only_qb_and_attemptless_kicker_are_not_free_zeros():
    kneel_only = line(dict(rush_attempts=0, rush_yards=0))      # kneels already subtracted
    assert part(ln=kneel_only, idx=index({("G", "P"): (3, 0, 0)})).state == el.ACTIVE_NO_OPPORTUNITY
    kicker = part(ln=None, idx=index({("G", "P"): (0, 0, 6)}), kickers={"P"})
    assert kicker.state == el.ACTIVE_NO_OPPORTUNITY and not el.eligible(kicker)


def test_snaps_without_a_stats_row_still_count_as_played_if_opportunity():
    assert part(ln=line(dict(targets=1), stats_row=False), idx=index({("G", "P"): (20, 0, 0)})).state == el.PLAYED


def test_snap_counts_not_published_is_unknown_not_zero():
    p = part(idx=index(games=()))
    assert p.state == el.UNKNOWN and p.state in el.UNSETTLED_STATES


def test_dst_follows_the_game():
    assert el.dst_participation(game_id="G", game_completed=True).state == el.PLAYED
    assert el.dst_participation(game_id=None, game_completed=False).state == el.BYE


def _scored(pos, entity, total, usage_targets=10):
    ln = st.make_line(st.PLAYER, entity, dict(targets=usage_targets, rush_attempts=usage_targets))
    return (pos, ln, D(total), True)


def test_dynamic_vacancy_is_strictly_worse_than_the_worst_real_starter():
    scored = [_scored("WR", "a", "-12.5"), _scored("WR", "b", "3"), _scored("RB", "c", "-4"),
              ("WR", st.make_line(st.PLAYER, "bench", dict(targets=0)), D("-30"), False)]   # did not play
    mins = vc.starter_pool_minimums(scored)
    rule = vc.vacancy_rule("FLEX", ("RB", "WR", "TE"), {"policy": "C", "margin": "2.00"}, mins)
    assert rule.points == D("-14.50") and not rule.forfeit
    assert "a" in rule.explanation or "-12.5" in rule.explanation


def test_vacancy_floor_is_below_every_player_who_played_even_outside_the_pool():
    rows = [_scored("QB", f"q{i}", "5", usage_targets=40 - i) for i in range(32)]
    rows.append(_scored("QB", "gadget", "-40", usage_targets=1))   # outside the usage pool, but he played
    mins = vc.starter_pool_minimums(rows)
    assert mins["QB"][0] == D("-40")


def test_a_fumble_alone_is_not_a_scoring_opportunity():
    assert part(ln=line(dict(fumbles=1, fumbles_lost=1)), idx=index({("G", "P"): (0, 0, 9)})).state \
        == el.ACTIVE_NO_OPPORTUNITY


@pytest.mark.parametrize("policy, expected", [
    ({"policy": "A", "penalty": "-10.00"}, D("-10.00")),
    ({"policy": "B", "penalties": {"RB": "-9", "WR": "-11", "TE": "-6"}}, D("-11")),
    ({"policy": "C", "margin": "1.00"}, D("-5.00")),
])
def test_vacancy_policies(policy, expected):
    mins = {"RB": (D("-4"), "x"), "WR": (D("-1"), "y"), "TE": (D("2"), "z")}
    assert vc.vacancy_rule("FLEX", ("RB", "WR", "TE"), policy, mins).points == expected


def test_forfeit_policy_flags_and_fallback():
    r = vc.vacancy_rule("K", ("K",), {"policy": "D", "fallback": "-15.00"}, {})
    assert r.forfeit and r.points == D("-15.00")
