"""Draft-prep tiers and board: synthetic players only, no network, no real data."""
from __future__ import annotations

import csv
import itertools
import random

import pytest

from leaguepage.config import REPO_ROOT
from leaguepage.worstball.draftprep import board, tiers
from leaguepage.worstball.draftprep import model as m
from leaguepage.worstball.draftprep.model import ProjPlayer, ValuedPlayer


def brute_min_sse(values, k):
    best = float("inf")
    for labels in itertools.product(range(k), repeat=len(values)):
        best = min(best, tiers.sse(values, list(labels)))
    return best


def vp(key, pos, value, sd=0.1, name=None, **kw):
    p = ProjPlayer(key=key, pos=pos, name=name or f"Player {key}", team="KC", games=15.0, **kw)
    return ValuedPlayer(player=p, ppg=value + 5, ppg_sd=sd * 2, total=(value + 5) * 15,
                        replacement=5.0, value=value, value_sd=sd)


# --- ckmeans ------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(12))
def test_ckmeans_matches_brute_force(seed):
    rng = random.Random(seed)
    n = rng.randint(2, 7)
    values = [round(rng.uniform(-5, 5), 2) for _ in range(n)]
    for k in (1, 2, 3):
        labels = tiers.ckmeans(values, k)
        assert len(labels) == n
        assert tiers.sse(values, labels) == pytest.approx(brute_min_sse(values, k), abs=1e-9)


def test_ckmeans_labels_ascend_with_value_and_keep_ties_together():
    values = [3.0, 1.0, 3.0, 10.0, 1.0, 9.5, 2.0]
    labels = tiers.ckmeans(values, 3)
    pairs = sorted(zip(values, labels))
    assert [lab for _, lab in pairs] == sorted(lab for _, lab in pairs)
    assert labels[0] == labels[2] and labels[1] == labels[4]
    assert labels[3] == labels[5] == 2


def test_ckmeans_clamps_k():
    assert tiers.ckmeans([], 3) == []
    assert tiers.ckmeans([2.0, 2.0, 2.0], 4) == [0, 0, 0]
    assert sorted(set(tiers.ckmeans([1.0, 5.0], 9))) == [0, 1]


# --- choosing k and the SD rule ---------------------------------------------------

def test_well_separated_groups_become_three_tiers():
    values = [10.0, 10.1, 9.9, 5.0, 5.1, 4.9, 0.0, 0.1, -0.1]
    labels = tiers.tier_labels(values, [0.2] * 9, max_k=6)
    assert labels == [1, 1, 1, 2, 2, 2, 3, 3, 3]
    assert tiers.choose_k(values, [0.2] * 9, 6) == 3


def test_sd_rule_merges_groups_closer_than_one_combined_sd():
    values = [10.0, 10.1, 9.9, 5.0, 5.1, 4.9, 0.0, 0.1, -0.1]
    # a gap of 5 with sd 4 per player: combined sd ~5.7 > 5, so no honest break
    assert tiers.choose_k(values[:6], [4.0] * 6, 6, min_sep=1.0) == 1
    # same sds over three groups: the 10-vs-2.5 break (7.5 > 5.7) survives, a third does not
    assert tiers.choose_k(values, [4.0] * 9, 6, min_sep=1.0) == 2
    # only the top group is uncertain: combined sd sqrt(16+0.01) ~ 4 < 5 keeps both breaks
    sds = [4.0] * 3 + [0.1] * 6
    assert tiers.choose_k(values, sds, 6, min_sep=1.0) == 3
    # top group very uncertain (combined sd ~6 > 5): top and middle cannot both be tiers of their own
    sds = [6.0] * 3 + [0.1] * 6
    labels = tiers.tier_labels(values, sds, 6, min_sep=1.0)
    assert max(labels) == 2
    assert labels[0] == labels[1] == labels[2] and labels[6] == labels[7] == labels[8] == 2


def test_every_chosen_break_respects_the_separation():
    rng = random.Random(7)
    values = sorted((rng.gauss(0, 3) for _ in range(60)), reverse=True)
    sds = [rng.uniform(0.2, 1.5) for _ in values]
    labels = tiers.tier_labels(values, sds, 10)
    groups = {}
    for v, s, t in zip(values, sds, labels):
        groups.setdefault(t, []).append((v, s))
    for t in range(1, max(labels)):
        a, b = groups[t], groups[t + 1]
        mean_a = sum(v for v, _ in a) / len(a)
        mean_b = sum(v for v, _ in b) / len(b)
        rms = lambda g: (sum(s * s for _, s in g) / len(g)) ** 0.5  # noqa: E731
        assert (mean_a - mean_b) >= tiers.MIN_SEPARATION * (rms(a) ** 2 + rms(b) ** 2) ** 0.5 - 1e-9


def test_zero_sd_and_single_value():
    assert tiers.tier_labels([4.0], [0.0], 5) == [1]
    assert tiers.tier_labels([], [], 5) == []
    with pytest.raises(ValueError):
        tiers.tier_labels([1.0, 2.0], [0.1], 3)


# --- assign ------------------------------------------------------------------------

def make_pool(seed=3):
    rng = random.Random(seed)
    pool = []
    for pos, n in (("QB", 20), ("RB", 40), ("WR", 45), ("TE", 15), ("K", 12), ("DEF", 12)):
        for i in range(n):
            pool.append(vp(f"{pos}{i:02d}", pos, rng.gauss(0, 2), sd=rng.uniform(0.1, 0.8)))
    return pool


def test_assign_tiers_are_monotone_in_value():
    pool = make_pool()
    ordered = tiers.assign(pool, depth_overall=100,
                           depth_position={"QB": 12, "RB": 24, "WR": 30, "TE": 10, "K": 8, "DEF": 8})
    assert [v.rank for v in ordered] == list(range(1, len(pool) + 1))
    assert all(a.value >= b.value for a, b in zip(ordered, ordered[1:]))
    assert all(a.tier <= b.tier for a, b in zip(ordered, ordered[1:]))
    top = [v.tier for v in ordered[:100]]
    assert all(v.tier == max(top) + 1 for v in ordered[100:])
    for pos in m.POSITIONS:
        pv = sorted((v for v in pool if v.player.pos == pos), key=lambda v: v.pos_rank)
        assert [v.pos_rank for v in pv] == list(range(1, len(pv) + 1))
        assert all(a.pos_tier <= b.pos_tier for a, b in zip(pv, pv[1:]))
        assert pv[0].pos_tier == 1


def test_assign_depth_beyond_gets_last_tier_plus_one():
    pool = [vp(f"Q{i}", "QB", 10.0 - i * 3, sd=0.01) for i in range(5)]
    tiers.assign(pool, depth_overall=3, depth_position={"QB": 2})
    by = {v.player.key: v for v in pool}
    assert [by[f"Q{i}"].tier for i in range(5)] == [1, 2, 3, 4, 4]
    assert [by[f"Q{i}"].pos_tier for i in range(5)] == [1, 2, 3, 3, 3]


def test_assign_is_deterministic_on_ties():
    pool = [vp("b", "WR", 1.0, name="Bee"), vp("a", "WR", 1.0, name="Aye")]
    ordered = tiers.assign(pool)
    assert [v.player.name for v in ordered] == ["Aye", "Bee"]


# --- board -------------------------------------------------------------------------

EVIL = "<script>alert('x')</script> & \"Q\""

META = {"title": "Test board", "ruleset_key": "clear_v0.6_candidate", "ruleset_fingerprint": "abc123def4567890ffff",
        "league_config": "config/worstball/official_sample.json",
        "snapshots": [{"kind": "sleeper-week", "retrieved_at": "2026-09-12T00:00:00Z", "sha256": "f" * 64}],
        "weights_version": "w-test", "code_version": "deadbeef", "generated_at": "2026-12-03T00:00:00Z"}


def board_pool():
    a = vp("00-1", "QB", 3.0, sources={"pass_attempts": m.SRC_SLEEPER_WEEK, "interceptions": m.SRC_BLEND,
                                     "fumbles_lost": m.SRC_POSITION, "pass_incompletions": m.SRC_DERIVED},
           adp=12.5, ecr=8, flags=[EVIL])
    b = vp("00-2", "RB", 1.0, name=EVIL)
    c = vp("KC", "DEF", -0.5, name="Kansas City")
    tiers.assign([a, b, c])
    return [a, b, c]


def test_source_mix():
    a = board_pool()[0]
    mx = board.source_mix(a.player)
    assert mx["proj"] == pytest.approx(0.5) and mx["hist"] == pytest.approx(1 / 6)
    assert mx["prior"] == pytest.approx(1 / 3)
    assert board.source_mix(ProjPlayer("x", "WR", "X", "KC", 1.0)) == {"proj": 0.0, "hist": 0.0, "prior": 0.0}


def test_html_escapes_everything_and_is_self_contained(tmp_path):
    out = board.render_html(board_pool(), dict(META, notes=[EVIL]), tmp_path / "b.html")
    text = out.read_text(encoding="utf-8")
    assert "<script>alert" not in text
    assert "&lt;script&gt;alert(&#x27;x&#x27;)&lt;/script&gt; &amp; &quot;Q&quot;" in text
    assert "PRIVATE draft-prep board. Expected values, not facts" in text
    assert text.count("<script>") == 1
    for bad in ("http://", "https://", "src=", "<link", "@import"):
        assert bad not in text
    for needed in ("clear_v0.6_candidate", "abc123def4567890", "official_sample.json", "sleeper-week",
                   "ffffffffffff", "w-test", "deadbeef", "2026-12-03T00:00:00Z", "ADP 12.5 / ECR 8",
                   "Tier 1", "tab-def", "proj 50%"):
        assert needed in text


def test_html_without_market_data_drops_the_column(tmp_path):
    pool = [vp("a", "WR", 1.0), vp("b", "WR", 0.5)]
    tiers.assign(pool)
    text = board.render_html(pool, META, tmp_path / "b.html").read_text(encoding="utf-8")
    assert "ADP/ECR" not in text


def test_csv_round_trip_and_formula_guard(tmp_path):
    pool = board_pool()
    pool[2].player.name = "=HYPERLINK(1)"
    out = board.render_csv(pool, tmp_path / "b.csv")
    with open(out, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["key"] for r in rows] == ["00-1", "00-2", "KC"]
    assert rows[0]["adp"] == "12.5" and rows[0]["ecr"] == "8" and rows[0]["proj_share"] == "0.50"
    assert rows[1]["name"] == EVIL
    assert rows[2]["name"] == "'=HYPERLINK(1)"


@pytest.mark.parametrize("tree", ["editorial", "published", "archive", "refdata", "site"])
def test_board_refuses_protected_paths(tree):
    target = REPO_ROOT / tree / "draftprep-test-board.html"
    with pytest.raises(ValueError):
        board.render_html(board_pool(), META, target)
    with pytest.raises(ValueError):
        board.render_csv(board_pool(), target.with_suffix(".csv"))
    assert not target.exists() and not target.with_suffix(".csv").exists()


def test_board_refuses_the_league_database():
    with pytest.raises(ValueError):
        board.render_csv(board_pool(), REPO_ROOT / "data" / "league.sqlite3")


def test_default_path_is_under_boards_dir():
    p = board._default_path(META, "html")
    assert p.parent == board.BOARDS_DIR
    assert p.name == "board-clear-v0-6-candidate.html"


def test_default_separation_lets_a_realistic_spread_break_into_tiers():
    # Regression: separation is measured in per-player SDs, and at the old
    # default of 1.0 a top-60 spread of 1.5 SDs was always one tier, which
    # made the backtest's tier-monotonicity check vacuous.
    values = [1.5 - 0.025 * i for i in range(60)]
    assert tiers.MIN_SEPARATION == 0.5
    assert max(tiers.tier_labels(values, [1.0] * 60, max_k=10)) >= 2
    assert max(tiers.tier_labels(values, [1.0] * 60, max_k=10, min_sep=1.0)) == 1
