"""The automatic lineup optimizer against brute force, plus its legal-lineup rules."""
from __future__ import annotations

import itertools
import random
from decimal import Decimal

import pytest

from leaguepage.worstball.lineup import Candidate, LineupError, optimal_lineup, DEFAULT_SLOT_ELIGIBILITY

D = Decimal
SLOTS = ("QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "K", "DST")


def brute_force(slots, cands):
    """Every injective assignment of candidates-or-vacancy to slots; lexicographic best."""
    best = None
    options = [None] + list(range(len(cands)))
    pool = sorted(cands, key=lambda c: c.player_id)
    for combo in itertools.product(options, repeat=len(slots)):
        used = [i for i in combo if i is not None]
        if len(used) != len(set(used)):
            continue
        ok = all(i is None or set(pool[i].positions) & set(DEFAULT_SLOT_ELIGIBILITY[s])
                 for s, i in zip(slots, combo))
        if not ok:
            continue
        filled = len(used)
        pts = sum((pool[i].points for i in used), D(0))
        seq = tuple("￿" if i is None else pool[i].player_id for i in combo)
        key = (filled, pts)
        if best is None or key > best[0] or (key == best[0] and seq < best[1]):
            best = (key, seq)
    return best


def random_roster(rng, n):
    positions = [("QB",), ("RB",), ("WR",), ("TE",), ("RB", "WR"), ("WR", "TE"), ("K",), ("DEF",), ("QB", "TE")]
    return [Candidate(f"p{i:02d}", rng.choice(positions), D(rng.randint(-1500, 2500)) / 100) for i in range(n)]


@pytest.mark.parametrize("seed", range(40))
def test_matches_brute_force_on_small_rosters(seed):
    rng = random.Random(seed)
    slots = rng.choice([("QB", "RB", "WR", "FLEX"), ("RB", "RB", "WR", "TE", "FLEX"),
                        ("QB", "WR", "WR", "FLEX", "K", "DST"), ("RB", "FLEX", "FLEX", "TE")])
    cands = random_roster(rng, rng.randint(0, 7))
    got = optimal_lineup(slots, cands)
    (filled, pts), seq = brute_force(slots, cands)
    assert (got.filled, got.points) == (filled, pts)
    assert tuple("￿" if p is None else p for p in got.starters) == seq


@pytest.mark.parametrize("seed", range(15))
def test_class_pruning_stays_exact_with_crowded_positions_and_ties(seed):
    rng = random.Random(1000 + seed)
    cands = [Candidate(f"x{i:02d}", rng.choice([("RB",), ("WR",), ("RB", "WR")]), D(rng.choice([-3, 0, 2, 2, 5])))
             for i in range(9)]
    slots = ("RB", "WR", "FLEX")
    got = optimal_lineup(slots, cands)
    (filled, pts), seq = brute_force(slots, cands)
    assert (got.filled, got.points) == (filled, pts)
    assert tuple("￿" if p is None else p for p in got.starters) == seq


def test_full_format_with_bench_picks_best_flex_and_mandatory_negatives():
    cands = [
        Candidate("qb1", ("QB",), D("24.40")), Candidate("qb2", ("QB",), D("30.00")),
        Candidate("rb1", ("RB",), D("11.00")), Candidate("rb2", ("RB",), D("8.00")),
        Candidate("rb3", ("RB",), D("5.40")), Candidate("rb4", ("RB",), D("3.00")),
        Candidate("wr1", ("WR",), D("9.28")), Candidate("wr2", ("WR",), D("-8.70")),
        Candidate("te1", ("TE",), D("5.24")), Candidate("te2", ("TE",), D("2.00")),
        Candidate("k1", ("K",), D("11.00")), Candidate("dst1", ("DEF",), D("14.60")),
    ]
    lu = optimal_lineup(SLOTS, cands)
    assert lu.starters == ("qb2", "rb1", "rb2", "wr1", "wr2", "te1", "rb3", "k1", "dst1")
    assert lu.filled == 9 and "wr2" in lu.starters  # forced negative WR
    assert lu.points == D("85.82")


def test_negative_scorer_beats_vacancy():
    lu = optimal_lineup(("WR",), [Candidate("w", ("WR",), D("-20"))])
    assert lu.starters == ("w",) and lu.points == D("-20")


def test_vacancy_when_nobody_eligible():
    lu = optimal_lineup(("QB", "K"), [Candidate("q", ("QB",), D("3"))])
    assert lu.starters == ("q", None) and lu.vacancies == (1,)


def test_multi_position_player_fills_where_it_helps_most():
    # the RB/WR player must play WR so the pure RB can start too
    cands = [Candidate("a", ("RB", "WR"), D("10")), Candidate("b", ("RB",), D("9")), Candidate("c", ("WR",), D("-5"))]
    lu = optimal_lineup(("RB", "WR"), cands)
    assert lu.starters == ("b", "a") and lu.points == D("19")


def test_no_player_twice_and_duplicates_rejected():
    lu = optimal_lineup(("FLEX", "FLEX"), [Candidate("a", ("RB",), D("50"))])
    assert lu.starters == ("a", None)
    with pytest.raises(LineupError):
        optimal_lineup(("RB",), [Candidate("a", ("RB",), D("1")), Candidate("a", ("RB",), D("2"))])


def test_flex_never_takes_a_qb_kicker_or_dst():
    cands = [Candidate("q", ("QB",), D("99")), Candidate("k", ("K",), D("99")), Candidate("d", ("DEF",), D("99"))]
    assert optimal_lineup(("FLEX",), cands).starters == (None,)


def test_tiebreak_is_stable_under_input_order():
    cands = [Candidate(f"r{i}", ("RB",), D("4")) for i in range(5)]
    a = optimal_lineup(("RB", "RB"), cands)
    b = optimal_lineup(("RB", "RB"), list(reversed(cands)))
    assert a == b and a.starters == ("r0", "r1")


def test_unknown_slot_rejected():
    with pytest.raises(LineupError):
        optimal_lineup(("IDP",), [])


def test_realistic_roster_size_is_fast():
    rng = random.Random(7)
    cands = random_roster(rng, 25)
    lu = optimal_lineup(SLOTS, cands)
    assert lu.filled <= 9
