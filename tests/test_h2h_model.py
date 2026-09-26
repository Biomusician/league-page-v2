"""The head-to-head win-probability model: the calibration contract.

Every test here is a property the brief demanded before a probability
could exist at all: identical teams are even, a better team is favoured,
noise pulls toward even, swapping the sides is exactly complementary, an
injury to a starter moves the number, and observed weeks earn weight as
they accumulate. The model's stage is private; the last tests pin that
nothing public carries it.
"""
from __future__ import annotations

import json
import random

import pytest

from leaguepage import h2h_inputs, h2h_model
from leaguepage.config import get_league
from leaguepage.h2h_model import (derive_constants, fit_player_beta, shrink_weight,
                                  win_probability, word_for)
from leaguepage.storage import Storage

from fixtures import populate_league
from season import populate_season, synthetic_adp

CTX = {"beta": 0.06, "sigma2": 400.0, "tau2": 250.0, "df_pool": 20,
       "league_mean": 125.0, "prior_intercept": 5.0, "constants_source": "test"}


def team(id_, *, scores=(), means=None, prior=2000.0, coverage=1.0, loss=0.0, **extra):
    means = list(means) if means is not None else [125.0] * len(scores)
    return {"id": id_, "name": f"Team {id_}", "observed_scores": list(scores),
            "week_means": means, "prior_value_available": prior,
            "prior_value_full": prior, "prior_coverage": coverage,
            "observed_lineup_loss": loss, **extra}


# ------------------------------------------------------------ calibration

def test_identical_teams_are_exactly_even():
    r = win_probability(team(1, scores=(120, 130)), team(2, scores=(120, 130)), CTX)
    assert r["status"] == "ok"
    assert abs(r["p_a"] - 0.5) < 1e-12
    assert r["display"] == (50, 50)
    assert r["word"] == "even"


def test_the_higher_expected_score_is_favoured_and_by_more_with_more_margin():
    base = team(2, scores=(120, 120))
    a10 = win_probability(team(1, scores=(130, 130)), base, CTX)
    a25 = win_probability(team(1, scores=(145, 145)), base, CTX)
    assert a10["p_a"] > 0.5
    assert a25["p_a"] > a10["p_a"]
    assert a10["display"][0] > 50 and a25["display"][0] > a10["display"][0]


def test_higher_variance_moves_the_number_toward_even():
    calm = win_probability(team(1, scores=(135, 135)), team(2, scores=(120, 120)), CTX)
    noisy = win_probability(team(1, scores=(135, 135), variance_override=1600.0),
                            team(2, scores=(120, 120), variance_override=1600.0), CTX)
    assert calm["p_a"] > noisy["p_a"] > 0.5


def test_swapping_the_sides_is_exactly_complementary():
    rng = random.Random(7)
    for _ in range(200):
        a = team(rng.randint(1, 12), scores=[rng.uniform(80, 180) for _ in range(rng.randint(0, 6))],
                 prior=rng.uniform(1600, 2300), loss=rng.uniform(0, 200))
        b = team(rng.randint(1, 12), scores=[rng.uniform(80, 180) for _ in range(rng.randint(0, 6))],
                 prior=rng.uniform(1600, 2300), loss=rng.uniform(0, 200))
        ab, ba = win_probability(a, b, CTX), win_probability(b, a, CTX)
        assert ab["status"] == ba["status"] == "ok"
        assert abs(ab["p_a"] - ba["p_b"]) < 1e-12
        assert ab["display"] == tuple(reversed(ba["display"]))
        assert sum(ab["display"]) == 100


def test_the_display_never_prints_a_certainty():
    r = win_probability(team(1, scores=(200, 200, 200, 200)), team(2, scores=(60, 60, 60, 60)), CTX)
    assert r["p_a"] > 0.99
    assert r["display"] == (99, 1)
    assert r["word"] == "heavy"


def test_a_starter_ruled_out_costs_the_team_on_both_evidence_layers():
    """The prior loses his lineup value; the observed mean loses what he
    contributed to the weeks it was built from."""
    healthy = win_probability(team(1, scores=(130, 130), prior=2100.0),
                              team(2, scores=(125, 125), prior=2000.0), CTX)
    # 150 lineup value out of the prior and he started every observed week
    hurt = win_probability(team(1, scores=(130, 130), prior=1950.0, loss=150.0),
                           team(2, scores=(125, 125), prior=2000.0), CTX)
    assert hurt["p_a"] < healthy["p_a"]
    # a player who never started costs the observed side nothing
    never = win_probability(team(1, scores=(130, 130), prior=1950.0, loss=0.0),
                            team(2, scores=(125, 125), prior=2000.0), CTX)
    assert hurt["p_a"] < never["p_a"] < healthy["p_a"]


def test_later_weeks_lean_on_observed_scoring_more():
    weights = [shrink_weight(n, CTX["tau2"], CTX["sigma2"]) for n in range(0, 11)]
    assert weights[0] == 0.0
    assert all(b > a for a, b in zip(weights, weights[1:]))
    assert weights[10] < 1.0
    # and the number moves with them: the same edge in observed scoring
    # counts for more after six weeks than after one
    one = win_probability(team(1, scores=(140,)), team(2, scores=(120,)), CTX)
    six = win_probability(team(1, scores=(140,) * 6), team(2, scores=(120,) * 6), CTX)
    assert six["p_a"] > one["p_a"]


def test_a_common_week_effect_is_not_evidence():
    """Both teams scored 20 more in a high-scoring week; the head-to-head
    should not read that as either of them improving."""
    flat = win_probability(team(1, scores=(130, 130), means=(125, 125)),
                           team(2, scores=(120, 120), means=(125, 125)), CTX)
    shifted = win_probability(team(1, scores=(130, 150), means=(125, 145)),
                              team(2, scores=(120, 140), means=(125, 145)), CTX)
    assert abs(flat["p_a"] - shifted["p_a"]) < 1e-9


# ------------------------------------------------------------ abstention

def test_missing_constants_abstain_with_the_reason():
    r = win_probability(team(1, scores=(120,)), team(2, scores=(120,)), {"beta": 0.06, "sigma2": 400.0})
    assert r["status"] == "abstain" and "tau2" in r["reason"]
    assert r["display"] is None


def test_a_lineup_off_the_board_with_too_few_weeks_abstains():
    r = win_probability(team(1, scores=(120,), coverage=0.2), team(2, scores=(120,)), CTX)
    assert r["status"] == "abstain" and "reference board" in r["reason"]
    # three weeks on one side are not enough: the other side runs on
    # scoring alone too, and one week cannot
    r = win_probability(team(1, scores=(120, 121, 119), coverage=0.2), team(2, scores=(120,)), CTX)
    assert r["status"] == "abstain"


def test_a_thin_prior_on_one_side_drops_the_prior_on_both():
    """Keeping the rated side's prior against the thin side's observed
    mean let the lineup board decide a game the board could not rate."""
    thin = team(1, scores=(120, 121, 119), coverage=0.2, prior=500.0)
    rated = team(2, scores=(120, 121, 119), prior=4000.0)
    r = win_probability(thin, rated, CTX)
    assert r["status"] == "ok" and r["basis"] == "observed-only"
    assert r["display"] == (50, 50)                  # same scoring, same odds
    assert r["sides"]["a"]["prior_mean"] is None and r["sides"]["b"]["prior_mean"] is None
    # with no prior the mean rests on the weeks alone: sigma2 / n
    assert abs(r["sides"]["a"]["mean_uncertainty"] - CTX["sigma2"] / 3) < 1e-9
    blended = win_probability(team(1, scores=(120, 121, 119), prior=500.0), rated, CTX)
    assert blended["basis"] == "blend" and blended["display"][1] > 50


def test_nothing_at_all_abstains():
    r = win_probability({"id": 1, "name": "Nobody"}, team(2, scores=(120,)), CTX)
    assert r["status"] == "abstain" and "no observed weeks" in r["reason"]


def test_one_side_without_a_prior_abstains_because_the_league_level_would_decide_it():
    """`a` cancels only when both sides carry it. With three observed weeks a
    side may stand without a prior, but then the other side must too."""
    no_prior = {"id": 1, "name": "Bare", "observed_scores": [120, 121, 119],
                "week_means": [125, 125, 125]}
    r = win_probability(no_prior, team(2, scores=(120, 121, 119)), CTX)
    assert r["status"] == "abstain" and "league level" in r["reason"]
    both_bare = win_probability(no_prior, dict(no_prior, id=2, name="Bare too"), CTX)
    assert both_bare["status"] == "ok" and both_bare["display"] == (50, 50)


def test_the_variance_interval_is_wide_on_twenty_degrees_of_freedom():
    lo, hi = h2h_model.chi2_interval(249.0, 20)
    assert lo < 160 and hi > 500          # roughly 146 to 520; the point is the width
    assert h2h_model.chi2_interval(None, 20) is None
    assert h2h_model.chi2_interval(10.0, 0) is None


def test_the_tau2_interval_is_the_spreads_interval_less_the_noise():
    """tau2 is the observed spread of team means minus sigma2/W. The chi-
    square interval belongs to the spread; the noise comes off both ends
    and the floor is zero."""
    spread, noise = 300.0, 120.0
    lo_s, hi_s = h2h_model.chi2_interval(spread, 20)
    lo, hi = h2h_model.tau2_interval(spread, 20, noise)
    assert (lo, hi) == (max(0.0, lo_s - noise), hi_s - noise)
    assert h2h_model.tau2_interval(100.0, 20, 120.0)[0] == 0.0
    assert h2h_model.tau2_interval(None, 20, 1.0) is None


def test_the_ledger_line_names_the_median_game_where_a_league_plays_one():
    r = win_probability(team(1, scores=(135, 135)), team(2, scores=(120, 120)), CTX)
    assert "median game" not in h2h_model.describe(r, "A", "B")
    assert "head-to-head only" in h2h_model.describe(r, "A", "B", median_game=True)


def test_the_description_names_the_stage_and_never_reads_as_copy():
    r = win_probability(team(1, scores=(135, 135)), team(2, scores=(120, 120)), CTX)
    line = h2h_model.describe(r, "Alpha", "Bravo")
    assert "Model edge (private-uncalibrated)" in line
    assert "not for print" in line
    assert h2h_model.STAGE == h2h_model.STAGE_PRIVATE
    abstained = h2h_model.describe(win_probability({"id": 1}, team(2, scores=(1,)), CTX), "A", "B")
    assert abstained.startswith("Model edge: abstains")


def test_the_word_bands():
    assert word_for((50, 50)) == "even"
    assert word_for((55, 45)) == "even"
    assert word_for((56, 44)) == "edge"
    assert word_for((70, 30)) == "favourite"
    assert word_for((85, 15)) == "heavy"


# ------------------------------------------------------------ fitting

def test_beta_is_recovered_from_a_known_line():
    pairs = [(v, 2.0 + 0.05 * v) for v in range(0, 250, 5)]
    fit = fit_player_beta(pairs)
    assert abs(fit["beta"] - 0.05) < 1e-9
    assert abs(fit["intercept"] - 2.0) < 1e-9
    assert fit["r2"] > 0.999


def test_constants_from_a_known_two_way_layout():
    """Team effects of +10/-10 and week effects of +5/-5 with no noise:
    the week effect must vanish from sigma2 and the team spread must land
    in tau2 (less nothing, because the prior explains none of it)."""
    weeks = {1: 5.0, 2: -5.0, 3: 0.0}
    teams = {1: 10.0, 2: -10.0, 3: 0.0, 4: 4.0}
    team_weeks = {rid: {wk: 120.0 + t + w for wk, w in weeks.items()} for rid, t in teams.items()}
    d = derive_constants(team_weeks, {rid: 2000.0 for rid in teams}, beta=0.05)
    assert abs(d["sigma2"]) < 1e-9
    assert abs(d["league_mean"] - 121.0) < 1e-9
    import statistics
    assert abs(d["tau2"] - statistics.variance([121 + t for t in teams.values()])) < 1e-9
    assert d["prior_intercept"] == pytest.approx(121.0 - 0.05 * 2000.0)


def test_noise_lands_in_sigma2_not_tau2():
    rng = random.Random(3)
    team_weeks = {rid: {wk: 120.0 + rng.gauss(0, 15) for wk in range(1, 9)} for rid in range(1, 13)}
    d = derive_constants(team_weeks, {rid: 2000.0 for rid in range(1, 13)}, beta=0.05)
    assert 120 < d["sigma2"] < 340          # 15^2 = 225, twelve teams by eight weeks
    assert d["tau2"] < d["sigma2"] / 2     # no real team spread was put in


# ------------------------------------------------------------ inputs

DISCO = get_league("disco")
SEASON = "2027"


@pytest.fixture
def season_db(tmp_path, monkeypatch):
    import leaguepage.adp as adp_mod
    import leaguepage.team_analytics as ta_mod
    board = synthetic_adp(12)
    monkeypatch.setattr(adp_mod, "load_adp_for_league", lambda league, *a, **k: board)
    monkeypatch.setattr(ta_mod, "load_adp_for_league", lambda league, *a, **k: board)
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_season(s, DISCO, teams=12, weeks_played=3, current_week=4,
                        season=SEASON, seed=5)
    return db


def test_the_inputs_read_completed_weeks_only_and_every_roster(season_db):
    with Storage(season_db) as s:
        bundle = h2h_inputs.league_bundle(s, DISCO, 4)
    assert bundle["completed_weeks"] == [1, 2, 3]
    assert len(bundle["teams"]) == 12
    for t in bundle["teams"].values():
        assert len(t["observed_scores"]) == 3
        assert len(t["week_means"]) == 3
        assert t["prior_value_available"] >= 0


def test_constants_derive_from_the_season_and_the_week_runs_on_them(season_db, tmp_path):
    with Storage(season_db) as s:
        doc = h2h_inputs.derive_season_constants(s, [DISCO], 4)
        assert doc and doc["model_version"] == h2h_model.MODEL_VERSION
        assert doc["stage"] == h2h_model.STAGE_PRIVATE
        c = doc["constants"]["disco"]
        assert c["sigma2"] > 0 and c["df_pool"] == 22    # (12-1)*(3-1)
        odds = h2h_inputs.week_odds(s, DISCO, 4, constants=c)
        assert len(odds) == 6
        for res in odds.values():
            assert res["status"] == "ok", res["reason"]
            assert sum(res["display"]) == 100
            assert 1 <= res["display"][0] <= 99
        # a played week is a result, not a forecast
        played = h2h_inputs.week_odds(s, DISCO, 3, constants=c)
        assert all(r["status"] == "abstain" and "over" in r["reason"] for r in played.values())
        # the file round-trips through the loader
        base = tmp_path / "h2h"
        base.mkdir()
        h2h_inputs.constants_path(SEASON, base).write_text(json.dumps(doc), encoding="utf-8")
        loaded = h2h_inputs.load_constants(SEASON, "disco", base)
        assert loaded and abs(loaded["beta"] - c["beta"]) < 1e-12
        assert h2h_inputs.load_constants(SEASON, "surfeit", base) is None
        # and no file means abstention, never a guess
        empty = h2h_inputs.week_odds(s, DISCO, 4, base_dir=tmp_path / "nowhere")
        assert all(r["status"] == "abstain" and "no fitted constants" in r["reason"]
                   for r in empty.values())


def test_no_completed_weeks_means_no_constants(tmp_path):
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, DISCO, teams=12, season=SEASON)
        assert h2h_inputs.derive_league_constants(s, DISCO, 1) is None
