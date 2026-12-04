"""The tranche-5 v0.6 candidates: graded kicking, labels, rule card examples exact."""
from __future__ import annotations

from decimal import Decimal

import pytest

from leaguepage.worstball import acceptance, candidate_lab, rules, scoring
from leaguepage.worstball import stats as st

V06 = "candidates/clear_v0.6_candidate"
DROPS = "candidates/clear_drops_v0.6_candidate"
VOLUME = "candidates/clear_volume_v0.6_candidate"
ALL = [V06, DROPS, VOLUME]

# docs/worstball/RULE_CARD_v0.6.md, "Worked examples"
EXAMPLES = {
    "QB": (st.PLAYER, dict(pass_attempts=38, pass_completions=22, pass_yards=241, pass_tds=2,
                           pass_interceptions=1, sacks_taken=3, rush_attempts=5, rush_yards=22)),
    "RB": (st.PLAYER, dict(rush_attempts=19, rush_yards=71, rush_tds=1, targets=4, receptions=3, rec_yards=18)),
    "WR": (st.PLAYER, dict(targets=10, receptions=5, rec_yards=52, drops=1)),
    "K": (st.PLAYER, dict(fg_made=2, fg_made_0_29=1, fg_made_40_49=1, fg_missed_40_49=1, xp_made=3)),
    "DST": (st.DST, dict(points_allowed=27, net_yards_allowed=365, def_sacks=2, def_interceptions=1)),
}
EXPECTED = {
    V06: {"QB": "7.70", "RB": "1.70", "WR": "7.30", "K": "-0.50", "DST": "7.40"},
    DROPS: {"QB": "7.70", "RB": "1.70", "WR": "9.30", "K": "-0.50", "DST": "7.40"},
    VOLUME: {"QB": "7.70", "RB": "2.45", "WR": "8.55", "K": "-0.50", "DST": "7.40"},
}


@pytest.mark.parametrize("name", ALL)
def test_rule_card_worked_examples(name):
    rs = rules.load_ruleset(name)
    for pos, (entity, values) in EXAMPLES.items():
        s = scoring.score_line(st.make_line(entity, "X", values), rs, "CHARTED")
        assert s.status == scoring.COMPLETE
        assert s.total == Decimal(EXPECTED[name][pos]), pos


@pytest.mark.parametrize("name", ALL)
def test_kicking_is_graded_both_ways(name):
    rs = rules.load_ruleset(name)
    miss = [rs.coefficient(f"fg_miss_{b}") for b in ("0_29", "30_39", "40_49", "50_59", "60_plus")]
    made = [rs.coefficient(f"fg_made_{b}") for b in ("0_29", "30_39", "40_49", "50_59", "60_plus")]
    assert miss == sorted(miss, reverse=True) and len(set(miss)) == 5      # shorter misses pay more
    assert made == sorted(made, reverse=True) and all(m < 0 for m in made)  # longer makes cost more
    assert rs.coefficient("xp_made") == Decimal("-0.50")
    assert "fg_made" not in {r.id for r in rs.rules}                       # buckets replace the total


def test_variants_differ_only_where_the_card_says():
    base = {r.id: r.coefficient for r in rules.load_ruleset(V06).rules}
    drops = {r.id: r.coefficient for r in rules.load_ruleset(DROPS).rules}
    volume = {r.id: r.coefficient for r in rules.load_ruleset(VOLUME).rules}
    assert set(drops) - set(base) == {"drop"} and all(drops[k] == base[k] for k in base)
    assert volume.keys() == base.keys() and {k for k in base if base[k] != volume[k]} == {"reception"}


def test_box_score_final_except_the_drops_version():
    assert candidate_lab.gradeability(rules.load_ruleset(V06))["final_at_box_score"]
    assert candidate_lab.gradeability(rules.load_ruleset(VOLUME))["final_at_box_score"]
    assert candidate_lab.gradeability(rules.load_ruleset(DROPS))["charted_rules"] == ["drop"]


def test_drops_version_passes_every_comparison_when_charted():
    assert acceptance.failures(rules.load_ruleset(DROPS), "CHARTED") == []


def test_uncharted_drops_only_withhold_the_bonus():
    rs = rules.load_ruleset(DROPS)
    line = st.make_line(st.PLAYER, "X", dict(targets=10, receptions=5, rec_yards=52),
                        status={"drops": st.NOT_YET_AVAILABLE})
    s = scoring.score_line(line, rs, "CHARTED")
    assert s.status == scoring.INCOMPLETE and s.total == Decimal("7.30")


@pytest.mark.parametrize("name", ALL)
def test_labels_state_the_coefficient(name):
    for r in rules.load_ruleset(name).rules:
        per = r.label[r.label.rindex("(") + 1:r.label.rindex(")")]
        if " per " in per:
            pts, n = per.split(" per ")
            assert Decimal(pts) / Decimal(n) == r.coefficient, r.id
        else:
            assert Decimal(per.replace(" each", "").replace(" more", "")) == r.coefficient, r.id
