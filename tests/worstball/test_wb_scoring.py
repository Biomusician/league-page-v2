"""Balanced v0.2: the brief's section-10 fixtures, section-11 invariants, adversarial lines."""
from __future__ import annotations

import itertools
from decimal import Decimal

import pytest

from leaguepage.worstball import rules, scoring
from leaguepage.worstball import stats as st

RS = rules.load_ruleset("balanced_v0.2")
D = Decimal


def player(profile="CHARTED", **values):
    return scoring.score_line(st.make_line(st.PLAYER, "00-TEST", values), RS, profile)


def dst(**values):
    return scoring.score_line(st.make_line(st.DST, "TST", values), RS, "CHARTED")


def total(**values):
    s = player(**values)
    assert s.status == scoring.COMPLETE, s.problems
    return s.total


# --- section 10: exact fixtures --------------------------------------------

@pytest.mark.parametrize("values, expected", [
    (dict(rush_attempts=2, rush_yards=4), "0.90"),
    (dict(rush_attempts=20, rush_yards=40), "9.00"),
    (dict(rush_attempts=20, rush_yards=40, rush_tds=1), "2.00"),
    (dict(rush_attempts=20, rush_yards=40, rush_tds=2), "-5.00"),
    (dict(rush_attempts=20, rush_yards=100), "-3.00"),
    (dict(targets=3, receptions=1, rec_yards=7), "1.76"),
    (dict(targets=9, receptions=3, rec_yards=21), "5.28"),
    (dict(targets=9, receptions=3, rec_yards=21, drops=2), "9.28"),
    (dict(targets=9, receptions=3, rec_yards=21, drops=2, rec_tds=1), "2.28"),
    (dict(targets=8, receptions=5, rec_yards=60, rec_tds=1), "-8.70"),
    (dict(pass_attempts=38, pass_completions=17, pass_yards=190, pass_tds=1,
          pass_interceptions=3, sacks_taken=5), "20.40"),
    (dict(pass_attempts=38, pass_completions=17, pass_yards=190, pass_tds=1,
          pass_interceptions=3, sacks_taken=5, fumbles=1, fumbles_lost=1), "24.40"),
    (dict(fg_missed_0_29=1, fg_missed_40_49=1, xp_missed=1, fg_made=1, xp_made=1), "11.00"),
])
def test_section_10_player_fixtures(values, expected):
    assert scoring.fmt(total(**values)) == expected


def test_section_10_dst_fixtures():
    a = dst(points_allowed=31, net_yards_allowed=420, def_sacks=1)
    assert scoring.fmt(a.total) == "14.60"
    b = dst(points_allowed=0, net_yards_allowed=150, def_sacks=5, def_interceptions=3, def_tds=1)
    assert scoring.fmt(b.total) == "-19.75"


def test_contributions_carry_every_required_field_and_reconcile():
    s = player(pass_attempts=38, pass_completions=17, pass_yards=190, pass_tds=1,
               pass_interceptions=3, sacks_taken=5, fumbles=1, fumbles_lost=1)
    assert sum(c.points for c in s.contributions) == s.total
    assert sum(s.by_category().values()) == s.total
    inc = next(c for c in s.contributions if c.rule_id == "pass_incompletion")
    assert (inc.quantity, inc.coefficient, inc.points) == (21, D("0.75"), D("15.75"))
    assert inc.category == "inefficient_volume" and inc.status == st.OK
    assert "pass attempts - completions" in inc.evidence
    lost = next(c for c in s.contributions if c.rule_id == "fumble_lost")
    assert lost.points == D("2.00")


def test_lost_fumble_is_four_points_not_more():
    base = total(rush_attempts=10, rush_yards=30)
    assert total(rush_attempts=10, rush_yards=30, fumbles=1, fumbles_lost=1) - base == D("4.00")
    assert total(rush_attempts=10, rush_yards=30, fumbles=1) - base == D("2.00")


def test_all_rule_signs_match_the_game_intent():
    by_id = {r.id: r.coefficient for r in RS.rules}
    positive = ["pass_incompletion", "pass_int", "sack_taken", "rush_attempt", "target_no_catch",
                "drop", "fumble", "fumble_lost", "fg_miss_0_29", "fg_miss_30_39", "fg_miss_40_49",
                "fg_miss_50_59", "fg_miss_60_plus", "fg_blocked", "xp_miss", "xp_blocked",
                "dst_points_allowed", "dst_yards_allowed"]
    negative = ["pass_completion", "pass_yard", "pass_td", "rush_yard", "rush_td", "reception",
                "rec_yard", "rec_td", "two_pt", "return_td", "fg_made", "xp_made", "dst_baseline",
                "dst_sack", "dst_int", "dst_fumble_rec", "dst_safety", "dst_blocked_kick",
                "dst_def_td", "dst_st_td", "dst_conv_return"]
    assert set(positive) | set(negative) == set(by_id)
    assert all(by_id[r] > 0 for r in positive)
    assert all(by_id[r] < 0 for r in negative)


def test_all_categories_apply_regardless_of_position():
    # a WR who throws an interception and a QB who runs one in
    wr = st.make_line(st.PLAYER, "WR1", dict(pass_attempts=1, pass_interceptions=1, targets=5,
                                             receptions=2, rec_yards=10), position="WR")
    qb = st.make_line(st.PLAYER, "QB1", dict(rush_attempts=3, rush_yards=5, rush_tds=1), position="QB")
    assert scoring.score_line(wr, RS, "CORE").total == D("0.75") + D("4") + D("3.75") - D("0.5") - D("0.70")
    assert scoring.score_line(qb, RS, "CORE").total == D("2.55") - D("1") - D("7")


# --- section 11: invariants --------------------------------------------------

@pytest.mark.parametrize("k", [2, 3, 5])
def test_inefficient_workload_scales_proportionally(k):
    one = total(rush_attempts=12, rush_yards=20, targets=6, receptions=2, rec_yards=11,
                pass_attempts=10, pass_completions=4, pass_yards=30)
    many = total(rush_attempts=12 * k, rush_yards=20 * k, targets=6 * k, receptions=2 * k,
                 rec_yards=11 * k, pass_attempts=10 * k, pass_completions=4 * k, pass_yards=30 * k)
    assert many == one * k


def test_touchdowns_apply_exactly_their_coefficient():
    base = dict(pass_attempts=30, pass_completions=18, pass_yards=200, rush_attempts=5,
                rush_yards=10, targets=4, receptions=2, rec_yards=15)
    t0 = total(**base)
    assert total(**base, pass_tds=1) - t0 == D("-6.00")
    assert total(**base, rush_tds=1) - t0 == D("-7.00")
    assert total(**base, rec_tds=1) - t0 == D("-7.00")
    assert total(**base, return_tds=1) - t0 == D("-7.00")
    assert total(**base, two_pt_conversions=1) - t0 == D("-2.00")


def test_interception_and_fumble_increase_score():
    base = dict(pass_attempts=30, pass_completions=18, pass_yards=200)
    t0 = total(**base)
    assert total(**base, pass_interceptions=1) - t0 == D("4.00")
    assert total(**base, fumbles=1) > t0
    assert total(**base, fumbles=1, fumbles_lost=1) - total(**base, fumbles=1) == D("2.00")


def test_shorter_misses_are_worth_more():
    buckets = ["fg_missed_0_29", "fg_missed_30_39", "fg_missed_40_49", "fg_missed_50_59", "fg_missed_60_plus"]
    values = [total(**{b: 1}) for b in buckets]
    assert values == sorted(values, reverse=True) and len(set(values)) == len(values)
    assert total(fg_blocked=1) < total(fg_missed_60_plus=1) or total(fg_blocked=1) == D("1")


@pytest.mark.parametrize("stat, attempts", [("rush_yards", "rush_attempts"), ("rec_yards", "receptions"),
                                            ("pass_yards", "pass_completions")])
def test_productive_yards_decrease_score(stat, attempts):
    base = dict(rush_attempts=10, rush_yards=30, targets=5, receptions=3, rec_yards=20,
                pass_attempts=10, pass_completions=5, pass_yards=40)
    more = dict(base, **{stat: base[stat] + 25})
    assert total(**more) < total(**base)


def test_dst_points_and_tds_move_the_right_way():
    base = dict(points_allowed=17, net_yards_allowed=300, def_sacks=2)
    assert dst(**dict(base, points_allowed=24)).total > dst(**base).total
    assert dst(**dict(base, def_tds=1)).total == dst(**base).total - D("6")
    assert dst(**dict(base, net_yards_allowed=400)).total - dst(**base).total == D("2.00")


def test_identical_inputs_identical_scores():
    line = st.make_line(st.PLAYER, "X", dict(targets=7, receptions=3, rec_yards=22, drops=1))
    a, b = scoring.score_line(line, RS, "CHARTED"), scoring.score_line(line, RS, "CHARTED")
    assert a == b


def test_no_points_for_nonexistent_events():
    s = player()
    assert s.total == 0 and s.status == scoring.COMPLETE
    assert all(c.points == 0 for c in s.contributions)
    assert dst().total == D("-7.00")  # a played game still carries the baseline


def test_missing_data_never_scores_and_never_finalizes():
    for stat in st.PLAYER_STATS:
        line = st.make_line(st.PLAYER, "X", dict(targets=5, receptions=2, rec_yards=20, drops=1),
                            status={stat: st.NOT_YET_AVAILABLE})
        s = scoring.score_line(line, RS, "CHARTED")
        if stat in {r.stat for r in RS.rules_for(st.PLAYER, "CHARTED")} or stat in (
                "pass_attempts", "pass_completions", "targets", "receptions"):
            assert s.status == scoring.INCOMPLETE, stat
        missing = [c for c in s.contributions if c.status != st.OK]
        assert all(c.points == 0 and c.quantity is None for c in missing)


def test_missing_drops_cannot_help_compared_with_charted_zero():
    known = player(targets=9, receptions=3, rec_yards=21, drops=0)
    unknown = scoring.score_line(st.make_line(st.PLAYER, "X", dict(targets=9, receptions=3, rec_yards=21),
                                              status={"drops": st.NOT_YET_AVAILABLE}), RS, "CHARTED")
    assert unknown.total == known.total and unknown.status == scoring.INCOMPLETE


def test_core_profile_ignores_drops_entirely():
    s = player(profile="CORE", targets=9, receptions=3, rec_yards=21, drops=2)
    assert scoring.fmt(s.total) == "5.28"
    assert "drop" not in {c.rule_id for c in s.contributions}


# --- adversarial lines -----------------------------------------------------

def test_zero_denominators_are_fine():
    assert total(pass_attempts=0, targets=0, rush_attempts=0) == 0


def test_negative_yards_are_scored_not_rejected():
    assert total(rush_attempts=3, rush_yards=-6) == D("2.55") + D("1.20")
    assert total(targets=1, receptions=1, rec_yards=-4) == D("-0.25") + D("0.28")


@pytest.mark.parametrize("values", [
    dict(pass_attempts=10, pass_completions=11),
    dict(targets=2, receptions=3),
    dict(fumbles=0, fumbles_lost=1),
    dict(targets=4, receptions=1, drops=4),
    dict(pass_attempts=5, pass_completions=5, pass_interceptions=1),
    dict(pass_attempts=1, pass_completions=0, pass_yards=12),
    dict(rush_attempts=-1),
    dict(rush_attempts=2.5),
    dict(fumbles=True),
])
def test_impossible_or_mistyped_lines_are_invalid(values):
    s = player(**values)
    assert s.status == scoring.INVALID and s.total is None and s.problems


def test_lateral_yards_and_tds_without_a_catch_are_valid():
    # nflverse credits a lateral receiver with yards and a TD but no reception
    s = player(rec_yards=19, rec_tds=1)
    assert s.status == scoring.COMPLETE and s.total == D("-1.33") - D("7")


def test_null_values_are_not_zero():
    line = st.make_line(st.PLAYER, "X", dict(rush_attempts=None, rush_yards=None))
    s = scoring.score_line(line, RS, "CORE")
    assert s.status == scoring.INCOMPLETE


def test_unknown_or_duplicate_stats_are_rejected():
    line = st.StatLine(2026, 1, "REG", "g", st.PLAYER, "X", "T", "O", values={"carries": 4})
    assert scoring.score_line(line, RS, "CORE").status == scoring.INVALID
    bad = rules.to_dict(RS)
    bad["rules"].append(dict(bad["rules"][0], id="dup"))
    with pytest.raises(rules.RulesetError):
        rules.ruleset_from_dict(bad)


def test_dst_line_is_exactly_one_game():
    assert dst(games_played=2).status == scoring.INVALID


def test_ruleset_rejects_float_and_overprecise_coefficients():
    data = rules.to_dict(RS)
    data["rules"][0]["coefficient"] = 0.75
    with pytest.raises(rules.RulesetError):
        rules.ruleset_from_dict(data)
    data["rules"][0]["coefficient"] = "0.755"
    with pytest.raises(rules.RulesetError):
        rules.ruleset_from_dict(data)


def test_experimental_ruleset_never_touches_the_base():
    exp = rules.with_coefficients(RS, {"rush_td": "-9.00"}, ruleset_id="lab", version="x1")
    assert RS.coefficient("rush_td") == D("-7.00") and exp.coefficient("rush_td") == D("-9.00")
    assert exp.fingerprint != RS.fingerprint and exp.status == "EXPERIMENTAL"


def test_exact_arithmetic_over_many_lines():
    # 0.07 * yards and friends summed many times must never drift
    lines = [player(targets=t, receptions=r, rec_yards=y)
             for t, r, y in itertools.product(range(4, 9), range(0, 4), range(0, 60, 7)) if r <= t and (r or not y)]
    grand = sum((s.total for s in lines), D(0))
    assert grand == grand.quantize(D("0.01"))
    assert sum(sum(s.by_category().values()) for s in lines) == grand
