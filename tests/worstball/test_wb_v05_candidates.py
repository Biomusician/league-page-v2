"""The tranche-4 v0.5 candidates: box-score final, no restated rules, rule card examples exact."""
from __future__ import annotations

from decimal import Decimal

import pytest

from leaguepage.worstball import acceptance, candidate_lab, rules, scoring
from leaguepage.worstball import stats as st

CLEAR = "candidates/clear_v0.5_candidate"
ALT = "candidates/clear_alt_v0.5_candidate"

# docs/worstball/RULE_CARD_v0.5.md, "Worked examples"
EXAMPLES = {
    "QB": (st.PLAYER, dict(pass_attempts=38, pass_completions=22, pass_yards=241, pass_tds=2,
                           pass_interceptions=1, sacks_taken=3, rush_attempts=5, rush_yards=22)),
    "RB": (st.PLAYER, dict(rush_attempts=19, rush_yards=71, rush_tds=1, targets=4, receptions=3, rec_yards=18)),
    "WR": (st.PLAYER, dict(targets=10, receptions=5, rec_yards=52)),
    "K": (st.PLAYER, dict(fg_made=2, fg_missed_40_49=1, xp_made=3)),
    "DST": (st.DST, dict(points_allowed=27, net_yards_allowed=365, def_sacks=2, def_interceptions=1)),
}
EXPECTED = {
    CLEAR: {"QB": "7.70", "RB": "1.70", "WR": "7.30", "K": "1.00", "DST": "7.40"},
    ALT: {"QB": "7.85", "RB": "2.90", "WR": "7.30", "K": "1.00", "DST": "7.40"},
}


@pytest.mark.parametrize("name", [CLEAR, ALT])
def test_box_score_final_and_no_restated_rules(name):
    rs = rules.load_ruleset(name)
    assert all(r.tier == "CORE" for r in rs.rules)
    assert all(r.coefficient != 0 for r in rs.rules)
    c = candidate_lab.clarity(rs)
    assert c["overlapping_rules"] == [] and c["rules"] == 28
    # identical under both profiles: nothing waits for charting
    line = st.make_line(st.PLAYER, "X", EXAMPLES["WR"][1])
    assert scoring.score_line(line, rs, "CORE").total == scoring.score_line(line, rs, "CHARTED").total


@pytest.mark.parametrize("name", [CLEAR, ALT])
def test_only_the_drop_comparison_fails(name):
    rs = rules.load_ruleset(name)
    for profile in ("CORE", "CHARTED"):
        assert [f["check"] for f in acceptance.failures(rs, profile)] == \
            ["same line plus two drops scores higher"]


@pytest.mark.parametrize("name", [CLEAR, ALT])
def test_rule_card_worked_examples(name):
    rs = rules.load_ruleset(name)
    for pos, (entity, values) in EXAMPLES.items():
        s = scoring.score_line(st.make_line(entity, "X", values), rs, "CORE")
        assert s.status == scoring.COMPLETE
        assert s.total == Decimal(EXPECTED[name][pos]), pos


def test_candidates_differ_only_in_the_rushing_and_fumble_numbers():
    a = {r.id: r.coefficient for r in rules.load_ruleset(CLEAR).rules}
    b = {r.id: r.coefficient for r in rules.load_ruleset(ALT).rules}
    assert a.keys() == b.keys()
    assert {k for k in a if a[k] != b[k]} == {"rush_attempt", "rush_yard", "fumble_lost"}


@pytest.mark.parametrize("name", [CLEAR, ALT])
def test_labels_state_the_coefficient(name):
    # the label is what a manager reads; it must carry the rule's own number
    for r in rules.load_ruleset(name).rules:
        per = r.label[r.label.rindex("(") + 1:r.label.rindex(")")]
        if " per " in per:
            pts, n = per.split(" per ")
            assert Decimal(pts) / Decimal(n) == r.coefficient, r.id
        else:
            assert Decimal(per.replace(" each", "")) == r.coefficient, r.id
