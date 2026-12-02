"""Calibration machinery on synthetic populations: exact fast path, balance math, no hindsight."""
from __future__ import annotations

import pytest

from leaguepage.worstball import backtest as bt
from leaguepage.worstball import calibration as cb
from leaguepage.worstball import rules

RS = rules.load_ruleset("balanced_v0.2")


def rec(season, week, pos, pid, q, usage=10, played=True, hp=0.0):
    return cb.Rec(season, week, pos, pid, pid, "T", q, hp, usage, played, True)


def test_fast_path_equals_engine_quantities_times_coefficients():
    recs = [rec(2025, 1, "RB", "a", {"rush_attempt": 20, "rush_yard": 40}),
            rec(2025, 1, "WR", "b", {"target_no_catch": 6, "reception": 3, "rec_yard": 21, "drop": 2})]
    c = cb.coefs(RS)
    assert round(cb.fast_score(recs[0], c), 2) == 9.00
    assert round(cb.fast_score(recs[1], c), 2) == 9.28
    assert cb.verify_fast_path(recs, RS) == 0


def test_positional_balance_replacement_flex_and_vor():
    recs = []
    for i in range(40):
        recs.append(rec(2025, 1, "RB", f"r{i:02d}", {"rush_attempt": 40 - i}, usage=40 - i))
        recs.append(rec(2025, 1, "WR", f"w{i:02d}", {"target_no_catch": 30 - i}, usage=30 - i))
    pb = cb.pools(recs)
    c = cb.coefs(RS)
    bal = cb.positional_balance(pb, lambda r: cb.fast_score(r, c))
    # 24 RB and 24 WR start; FLEX merges the leftovers RB 13.60, 12.75, ... and WR 7.50, 6.25, ...:
    # ten RBs and two WRs (7.50, 6.25). The best RB left after that is RB#35 at 0.85 * 6.
    assert bal["FLEX"]["RB"] == 10 / 12 and bal["FLEX"]["WR"] == 2 / 12
    assert round(bal["RB"]["replacement_mean"], 2) == round(0.85 * 6, 2)
    assert 0 < bal["RB"]["vor_share"] < 1


def test_draft_board_uses_only_the_previous_season():
    recs = [rec(2024, w, "RB", "vet", {"rush_attempt": 20}) for w in range(1, 10)]
    recs += [rec(2025, w, "RB", "rookie", {"rush_attempt": 30}) for w in range(1, 10)]
    board = cb.draft_board(recs, 2025, lambda r: cb.fast_score(r, cb.coefs(RS)))
    assert ("vet", "RB") in board and ("rookie", "RB") not in board


def test_draft_board_skips_part_timers():
    recs = [rec(2024, w, "WR", "parttime", {"target_no_catch": 5}) for w in range(1, 4)]
    assert cb.draft_board(recs, 2025, lambda r: 1.0) == {}


def test_scaled_candidates_keep_signs():
    rs = bt.scaled(RS, ruleset_id="t", version="1", name="t", scales={"rush_td": 0.5, "rush_attempt": 1.2})
    assert str(rs.coefficient("rush_td")) == "-3.50" and str(rs.coefficient("rush_attempt")) == "1.02"
    with pytest.raises(ValueError):
        bt.scaled(RS, ruleset_id="t", version="1", name="t", scales={"rush_td": -1})


def test_named_candidates_preserve_the_games_signs():
    for rs in (bt.volume_candidate(RS), bt.disaster_candidate(RS)):
        for r in rs.rules:
            assert (r.coefficient > 0) == (RS.coefficient(r.id) > 0), r.id
        assert rs.status == "EXPERIMENTAL" and RS.coefficient("rush_attempt") == rules.load_ruleset(
            "balanced_v0.2").coefficient("rush_attempt")


def test_scenarios_match_hand_arithmetic():
    rows = {s["scenario"]: s["points"] for s in bt.scenarios(RS, 10.0)}
    assert rows["RB gains one rushing TD"] == -7.0
    assert rows["QB throws two more interceptions"] == 8.0 + 1.5     # two more attempts, both incompletions
    assert rows["DST allows another 100 yards"] == 2.0
    assert rows["K misses an easy FG instead of making it"] == 9.0
