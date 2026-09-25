"""One parser for the week an issue key names, and one spelling of the
label a reader sees.

Ten inline `int(key.removeprefix("week-"))` one-liners used to sit where
the key was "already known" to be a week; each was a place a non-week key
raised. `config.week_of` is the parser, `config.issue_label` the label,
and the label is spelled the way every published snapshot already spells
it, because those files are frozen.
"""
from __future__ import annotations

import pytest

from leaguepage.config import issue_label, week_key, week_of


@pytest.mark.parametrize("key,week", [
    ("week-01", 1), ("week-1", 1), ("week-12", 12), ("week-18", 18),
    ("draft", None), ("", None), ("week-", None), ("week-0", None), ("week-00", None),
    ("Week 1", None), ("Week 01", None),          # a label is not a key
    ("2026/week-03", None), ("week-03/lowdown", None),   # a path is not a key
    ("week-02.r2", None), ("week-02.json", None),        # a file name is not a key
    ("week-1a", None), ("week--1", None), ("week-+1", None), ("week-١", None),
    ("weeks-1", None), ("1", None), ("11", None),
])
def test_week_of_reads_a_key_and_nothing_that_merely_contains_one(key, week):
    assert week_of(key) == week


def test_week_key_and_week_of_are_inverses_on_the_canonical_spelling():
    for wk in range(1, 19):
        assert week_of(week_key(wk)) == wk
        assert week_key(wk) == f"week-{wk:02d}"


@pytest.mark.parametrize("key,label", [
    ("week-02", "Week 02"),     # exactly as the frozen snapshots spell it
    ("week-12", "Week 12"),
    ("draft", "Draft Issue"),
])
def test_issue_label_is_the_spelling_the_published_files_carry(key, label):
    assert issue_label(key) == label
