"""The frozen evaluation, executable: verdicts, week blocks, I1, distinct drafts."""
from __future__ import annotations

import random

from leaguepage.worstball import calibration as cb
from leaguepage.worstball import evaluation as ev


def test_verdict_needs_the_whole_interval_on_one_side():
    assert ev.verdict(0.82, 0.90, 0.80) == ev.PASS
    assert ev.verdict(0.70, 0.78, 0.80) == ev.FAIL
    assert ev.verdict(0.78, 0.83, 0.80) == ev.INCONCLUSIVE
    assert ev.verdict(0.8, 1.0, 0.7, 1.1) == ev.PASS
    assert ev.verdict(0.4, 2.5, 0.5, 2.0) == ev.INCONCLUSIVE        # straddles both bounds
    assert ev.verdict(float("nan"), 1.0, 0.5) == ev.INCONCLUSIVE
    assert ev.combine([ev.PASS, ev.PASS]) == ev.PASS
    assert ev.combine([ev.PASS, ev.INCONCLUSIVE]) == ev.INCONCLUSIVE
    assert ev.combine([ev.INCONCLUSIVE, ev.FAIL]) == ev.FAIL


def rec(season, week, pos, pid, pts, half_ppr=0.0, played=True, team="AAA"):
    return cb.Rec(season, week, pos, pid, pid, team, {"pts": pts}, half_ppr, 10, played, True)


def test_a_week_drawn_twice_stays_two_weeks():
    by_week = {(2026, 13): [rec(2026, 13, "RB", "a", 1.0)], (2026, 14): [rec(2026, 14, "RB", "b", 2.0)]}
    rng = random.Random(3)
    sample = ev.resample(by_week, rng)
    assert len(sample) == 2 and len({r.week for r in sample}) == 2
    assert all(r.week >= 1000 and r.season == 2026 for r in sample)
    # deterministic for a seed
    assert [r.pid for r in ev.resample(by_week, random.Random(3))] == [r.pid for r in sample]


def test_board_noise_drafts_distinct_rosters():
    """Without noise every seed drafts the same 12 rosters (Specialist H's
    pseudo-replication); with noise the leagues differ."""
    board = {(f"p{i}", pos): 10.0 - i * 0.01 for pos in ("QB", "RB", "WR", "TE", "K", "DEF") for i in range(60)}
    plain = [sorted(map(tuple, cb.draft(board, 12, random.Random(s)))) for s in (1, 2)]
    assert plain[0] == plain[1]
    noisy = [sorted(map(tuple, cb.draft(board, 12, random.Random(s), board_noise=2.0))) for s in (1, 2)]
    assert noisy[0] != noisy[1]
