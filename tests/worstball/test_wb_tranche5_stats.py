"""Tranche-5 stats: made field goals by distance and the charted split of uncaught targets (synthetic)."""
from __future__ import annotations

from leaguepage.nfl_stats import derive
from leaguepage.worstball import stats as st


def test_uncaught_split_is_a_partition_with_drop_first():
    # (play_id, receiver, complete); FTN plays: play_id -> [is_drop, is_catchable]
    targets = [["1", "A", True], ["2", "A", False], ["3", "A", False], ["4", "A", False], ["5", "B", False]]
    ftn = {"plays": {"1": [False, True], "2": [True, True], "3": [False, False], "4": [False, True],
                     "5": [True, False]}}
    out = derive.uncaught_by_receiver(targets, ftn)
    assert out == {"A": [1, 1, 1], "B": [1, 0, 0]}   # a flagged drop wins even if marked uncatchable


def test_fixture_fill_keeps_lines_valid():
    line = st.make_line(st.PLAYER, "X", dict(targets=9, receptions=3, drops=2, fg_made=2))
    assert line.values["uncatchable_targets"] == 4 and line.values["catchable_misses"] == 0
    assert line.values["fg_made_30_39"] == 2
    assert st.validate(line) == []


def test_explicit_split_is_respected():
    line = st.make_line(st.PLAYER, "X", dict(targets=6, receptions=1, drops=1, uncatchable_targets=3,
                                             catchable_misses=1))
    assert st.validate(line) == []


def test_split_that_does_not_add_up_is_invalid():
    line = st.make_line(st.PLAYER, "X", dict(targets=6, receptions=1, drops=1, uncatchable_targets=1,
                                             catchable_misses=1))
    assert any("uncaught targets" in p for p in st.validate(line))


def test_made_buckets_must_sum_to_made():
    line = st.make_line(st.PLAYER, "X", dict(fg_made=3, fg_made_0_29=1, fg_made_50_59=1))
    assert any("made field goals by distance" in p for p in st.validate(line))
    ok = st.make_line(st.PLAYER, "X", dict(fg_made=3, fg_made_0_29=1, fg_made_50_59=2))
    assert st.validate(ok) == []


def test_unknown_split_is_not_validated():
    # a game FTN has not charted: the split is NOT_YET_AVAILABLE, so no partition check applies
    line = st.make_line(st.PLAYER, "X", dict(targets=6, receptions=1, drops=0, uncatchable_targets=0),
                        status={s: st.NOT_YET_AVAILABLE for s in ("drops", "uncatchable_targets",
                                                                  "catchable_misses")})
    assert st.validate(line) == []
