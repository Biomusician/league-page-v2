"""Candidate-lab metrics (synthetic, offline)."""
from __future__ import annotations

from leaguepage.worstball import candidate_lab as lab
from leaguepage.worstball import rules


def _rs(rule_list, precision=2):
    return rules.ruleset_from_dict({"ruleset_id": "t", "version": "1", "precision": precision, "rules": rule_list})


def _rule(rid, stat, coef, category="mistake_bonus", entity="player", tier="CORE"):
    return {"id": rid, "stat": stat, "entity": entity, "label": rid, "coefficient": coef,
            "category": category, "tier": tier}


def test_nice_numbers():
    rs = _rs([
        _rule("pass_int", "pass_interceptions", "3.00"),
        _rule("sack_taken", "sacks_taken", "0.75"),
        _rule("rush_yard", "rush_yards", "-0.25", "competence_penalty"),
        _rule("rec_yard", "rec_yards", "-0.13", "competence_penalty"),
        _rule("dst_yards_allowed", "net_yards_allowed", "0.01", "inefficient_volume", entity="dst"),
    ])
    c = lab.clarity(rs)
    assert c["rules"] == 5
    assert c["not_nice"] == ["rec_yard", "sack_taken"]


def test_zero_coefficients_are_not_rules_and_overlaps_found():
    rs = _rs([
        _rule("pass_attempt", "pass_attempts", "0.08", "opportunity_credit"),
        _rule("pass_incompletion", "pass_incompletions", "0.65", "inefficient_volume"),
        _rule("target", "targets", "0.00", "opportunity_credit"),
        _rule("reception", "receptions", "-0.25", "competence_penalty"),
    ])
    c = lab.clarity(rs)
    assert c["rules"] == 3
    assert c["overlapping_rules"] == ["pass_attempt"]


def test_charted_rule_blocks_final_at_box_score():
    rs = _rs([_rule("drop", "drops", "2.00", tier="CHARTED"), _rule("fumble", "fumbles", "2.00")])
    g = lab.gradeability(rs)
    assert g["charted_rules"] == ["drop"] and not g["final_at_box_score"]


def test_early_window():
    assert lab._is_early(("2025-09-04", 20 * 60 + 20))      # Thursday night
    assert lab._is_early(("2025-09-07", 13 * 60))           # Sunday 1 pm
    assert not lab._is_early(("2025-09-07", 16 * 60 + 25))  # Sunday 4:25
    assert not lab._is_early(("2025-09-08", 20 * 60 + 15))  # Monday night
    assert lab._is_early(("", -1))                          # vacancies


def test_replay_raw_and_projected_flips():
    sun1, sun4, mon = ("2025-09-07", 780), ("2025-09-07", 985), ("2025-09-08", 1215)
    # A leads 10-0 after the early games; B's Monday player scores 15 and wins.
    a = [(sun1, 10.0, 2.0)]
    b = [(sun1, 0.0, 2.0), (mon, 15.0, 12.0)]
    g = lab._replay(a, b, 10.0, 15.0, 0, 1, None)
    assert g["late_flip"] and g["last_flip"] and g["changes"] == 1
    # projected: after 1 pm, A has 10 + 0 to come, B has 0 + 12 to come -> B already leads
    assert not g["late_flip_p"] and g["changes_p"] == 0
    # a 4 pm slot that changes nothing keeps the counts
    g2 = lab._replay(a + [(sun4, 0.0, 0.0)], b, 10.0, 15.0, 0, 1, 0)
    assert g2["upset"] is True        # team 0 was the favourite and lost


def test_swing_events_counts_big_non_yard_rules():
    class R:
        q = {"pass_int": 2, "rush_yard": 40, "sack_taken": 3}
    score = lab.scorer({"pass_int": 3.0, "rush_yard": -0.25, "sack_taken": 0.75})
    assert lab.swing_events(R, score) == 2


def test_lead_change_through_a_tie_counts_once():
    s1, s2, s3 = ("2025-09-07", 780), ("2025-09-07", 985), ("2025-09-08", 1215)
    # A leads, then tied, then B leads: one change, and the early leader (A) lost
    a = [(s1, 5.0, 0.0)]
    b = [(s2, 5.0, 0.0), (s3, 3.0, 0.0)]
    g = lab._replay(a, b, 5.0, 8.0, 0, 1, None)
    assert g["changes"] == 1 and g["late_flip"]
    # before the last slot the game was tied, so the last leader (A) is the one who lost
    assert g["last_flip"]


def test_baseline_is_never_a_swing_event():
    class R:
        q = {"dst_baseline": 1, "dst_def_td": 1}
    score = lab.scorer({"dst_baseline": -4.2, "dst_def_td": -6.0})
    assert lab.swing_events(R, score) == 1


def test_scorer_without_coefficients_reports_no_swing_count():
    assert lab.swing_events(type("R", (), {"q": {"pass_int": 1}}), lambda r: 0.0) == 0
