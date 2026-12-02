"""Worst Ball standings, all-play, median, ties and playoff brackets (synthetic)."""
from __future__ import annotations

from decimal import Decimal

import pytest

from leaguepage.worstball.standings import (
    GameResult, compute_standings, playoff_bracket, seed_order, week_median, bracket_order)

D = Decimal


def week(w, *pairs):
    rows = []
    for (a, pa), (b, pb) in pairs:
        rows.append(GameResult(w, a, b, D(pa), D(pb)))
        rows.append(GameResult(w, b, a, D(pb), D(pa)))
    return rows


def test_records_points_ties_streaks_and_negative_scores():
    results = week(1, (("A", "10.5"), ("B", "-3")), (("C", "7"), ("D", "7"))) + \
        week(2, (("A", "-1"), ("C", "-2")), (("B", "4"), ("D", "9")))
    rec = compute_standings(results)
    assert (rec["A"].wins, rec["A"].losses, rec["A"].ties) == (2, 0, 0)
    assert rec["A"].points_for == D("9.5") and rec["A"].points_against == D("-5")
    assert (rec["C"].ties, rec["D"].ties) == (1, 1)
    assert rec["A"].streak == "W2" and rec["B"].streak == "L2"
    # all-play week 1: A beats all three; C and D tie each other and beat B
    assert (rec["A"].all_play_wins, rec["A"].all_play_losses) == (3 + 1, 0 + 2)
    assert rec["C"].all_play_ties == 1
    assert rec["C"].win_pct == D("0.25")


def test_median_game_counts_as_a_game():
    results = week(1, (("A", "10"), ("B", "1")), (("C", "5"), ("D", "3")))
    rec = compute_standings(results, median_game=True)
    # median of 1,3,5,10 = 4
    assert week_median([D(1), D(3), D(5), D(10)]) == D(4)
    assert (rec["A"].wins, rec["A"].losses) == (2, 0)
    assert (rec["D"].wins, rec["D"].losses) == (0, 2)
    assert (rec["C"].wins, rec["C"].losses) == (2, 0)
    assert (rec["B"].wins, rec["B"].losses) == (0, 2)


def test_duplicate_team_week_rejected():
    rows = week(1, (("A", "1"), ("B", "2")))
    with pytest.raises(ValueError):
        compute_standings(rows + rows)


def test_seed_order_uses_points_for_then_all_play():
    results = week(1, (("A", "10"), ("B", "1")), (("C", "20"), ("D", "3")))
    order = seed_order(compute_standings(results))
    assert order == ["C", "A", "D", "B"]


def test_bracket_order():
    assert bracket_order(8) == [1, 8, 4, 5, 2, 7, 3, 6]


def test_six_team_bracket_fixed_with_byes_and_ties_to_higher_seed():
    r1 = {3: D("5"), 6: D("9"), 4: D("2"), 5: D("2")}
    games = playoff_bracket(6, [r1])
    first = [(g.high_seed, g.low_seed, g.winner_seed) for g in games if g.round == 1]
    assert (1, None, 1) in first and (2, None, 2) in first
    assert (4, 5, 4) in first           # tie -> higher seed
    assert (3, 6, 6) in first
    second = [(g.high_seed, g.low_seed) for g in games if g.round == 2]
    assert sorted(second) == [(1, 4), (2, 6)]


def test_reseed_pairs_best_with_worst():
    r1 = {3: D("1"), 6: D("9"), 4: D("9"), 5: D("1")}
    games = playoff_bracket(6, [r1], reseed=True)
    second = sorted((g.high_seed, g.low_seed) for g in games if g.round == 2)
    assert second == [(1, 6), (2, 4)]


def test_full_bracket_to_champion():
    rounds = [{3: D(1), 6: D(0), 4: D(1), 5: D(0)}, {1: D(1), 4: D(0), 2: D(0), 3: D(1)}, {1: D(0), 3: D(1)}]
    games = playoff_bracket(6, rounds)
    final = [g for g in games if g.round == 3]
    assert len(final) == 1 and final[0].winner_seed == 3
