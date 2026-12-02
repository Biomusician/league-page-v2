"""The automatic lineup optimizer against brute force, plus its legal-lineup rules."""
from __future__ import annotations

import itertools
import random
from decimal import Decimal

import pytest

from leaguepage.worstball.lineup import Candidate, LineupError, optimal_lineup, DEFAULT_SLOT_ELIGIBILITY

D = Decimal
SLOTS = ("QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "K", "DST")


def brute_force(slots, cands, vac=None):
    """Every injective assignment of candidates-or-vacancy to slots; lexicographic best."""
    vac = vac or {}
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
        pts = sum((pool[i].points for i in used), D(0)) + sum(
            (D(vac.get(s, 0)) for s, i in zip(slots, combo) if i is None), D(0))
        seq = tuple((1, "") if i is None else (0, pool[i].player_id) for i in combo)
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
    assert tuple((1, "") if p is None else (0, p) for p in got.starters) == seq


@pytest.mark.parametrize("seed", range(15))
def test_class_pruning_stays_exact_with_crowded_positions_and_ties(seed):
    rng = random.Random(1000 + seed)
    cands = [Candidate(f"x{i:02d}", rng.choice([("RB",), ("WR",), ("RB", "WR")]), D(rng.choice([-3, 0, 2, 2, 5])))
             for i in range(9)]
    slots = ("RB", "WR", "FLEX")
    got = optimal_lineup(slots, cands)
    (filled, pts), seq = brute_force(slots, cands)
    assert (got.filled, got.points) == (filled, pts)
    assert tuple((1, "") if p is None else (0, p) for p in got.starters) == seq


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



def test_vacancy_goes_to_the_cheapest_empty_slot():
    # critic 3's repro: one RB for RB, RB, FLEX; RB vacancy -7, FLEX vacancy -14
    slots = ("QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "K", "DST")
    cands = [Candidate("q1", ("QB",), D(3)), Candidate("r1", ("RB",), D(4)), Candidate("w1", ("WR",), D(2)),
             Candidate("w2", ("WR",), D(1)), Candidate("t1", ("TE",), D(0)), Candidate("k1", ("K",), D(5)),
             Candidate("d1", ("DEF",), D(6))]
    vac = {"QB": D("-30"), "RB": D("-7"), "WR": D("-14"), "TE": D("-10"), "FLEX": D("-14"), "K": D("-9"),
           "DST": D("-20")}
    lu = optimal_lineup(slots, cands, vacancy_points=vac)
    assert lu.starters[6] == "r1" and lu.starters[1] is None and lu.starters[2] is None
    assert lu.points + sum(vac[slots[i]] for i in lu.vacancies) == D("7")


@pytest.mark.parametrize("seed", range(25))
def test_matches_brute_force_with_slot_specific_vacancy_costs(seed):
    rng = random.Random(500 + seed)
    slots = rng.choice([("RB", "RB", "FLEX"), ("QB", "WR", "FLEX", "TE"), ("RB", "WR", "TE", "FLEX", "K")])
    cands = random_roster(rng, rng.randint(0, 5))
    vac = {s: D(rng.randint(-20, -1)) for s in set(slots)}
    got = optimal_lineup(slots, cands, vacancy_points=vac)
    (filled, pts), seq = brute_force(slots, cands, vac)
    assert got.filled == filled
    assert tuple((1, "") if p is None else (0, p) for p in got.starters) == seq


def test_ids_that_sort_after_any_marker_are_still_players():
    high = [chr(0xFFFF), chr(0x1F600)]
    lu = optimal_lineup(("RB", "FLEX"), [Candidate(high[0], ("RB",), D(1)), Candidate(high[1], ("RB",), D(0))])
    assert set(lu.starters) == set(high) and lu.filled == 2


def test_standard_format_stays_fast():
    import time
    rng = random.Random(3)
    worst = 0.0
    for _ in range(20):
        cands = random_roster(rng, 20)
        t0 = time.perf_counter()
        optimal_lineup(SLOTS, cands)
        worst = max(worst, time.perf_counter() - t0)
    assert worst < 2.0
