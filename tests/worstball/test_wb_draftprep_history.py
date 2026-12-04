"""Draft-prep history priors: synthetic records only, no files, no network."""
from __future__ import annotations

import pickle

import pytest

from leaguepage.worstball.draftprep import history as h
from leaguepage.worstball.draftprep import model as dm


def rec(season, week, key, pos, stats, *, team="AAA", opp="BBB", played=True):
    return h.HistRec(season, week, key, pos, team, opp, key, dict(stats), played)


def qb_game(season, week, key, att, cmp, ints=0, team="AAA"):
    return rec(season, week, key, "QB", {"pass_attempts": att, "pass_completions": cmp, "pass_yards": 7 * cmp,
                                         "pass_tds": 1, "pass_interceptions": ints, "sacks_taken": 2,
                                         "rush_attempts": 3, "rush_yards": 10, "rush_tds": 0,
                                         "receptions": 0, "fumbles_lost": 0}, team=team)


def dst_game(season, week, team, opp, pa, yds=300):
    return rec(season, week, team, "DEF", {"points_allowed": pa, "net_yards_allowed": yds, "def_sacks": 2,
                                           "def_interceptions": 1, "def_fumble_recoveries": 0, "def_tds": 0,
                                           "st_tds": 0, "def_safeties": 0, "def_blocked_kicks": 0},
               team=team, opp=opp)


# --- as_of excludes the target season and later -------------------------------------

def test_as_of_excludes_target_season_and_later():
    hist = [qb_game(2023, 1, "Q1", 30, 15), qb_game(2023, 2, "Q1", 30, 15),
            qb_game(2024, 1, "Q1", 30, 30), qb_game(2025, 1, "Q1", 30, 30),
            qb_game(2024, 1, "ROOKIE24", 30, 30)]
    t = h.priors(hist, 2024)
    assert t.seasons == [2023]
    assert t.players["Q1"].raw["comp_pct"] == pytest.approx(0.5)
    assert t.pos_mean["QB"]["comp_pct"] == pytest.approx(0.5)
    assert "ROOKIE24" not in t.players
    # a later season changes nothing about the 2024 table
    t2 = h.priors(hist + [qb_game(2024, 2, "Q1", 40, 40), qb_game(2026, 1, "Q1", 40, 0)], 2024)
    assert t2.players["Q1"].rates == t.players["Q1"].rates
    assert h.before(hist, 2024) == hist[:2]


def test_availability_volume_and_environment_respect_as_of():
    hist = [qb_game(2023, w, "Q1", 30, 15) for w in (1, 2)] + [qb_game(2024, w, "Q1", 50, 25) for w in (1, 2, 3)]
    hist += [dst_game(2023, w, "AAA", "BBB", 10) for w in (1, 2, 3, 4)]
    hist += [dst_game(2024, w, "AAA", "BBB", 40) for w in (1, 2, 3, 4)]
    vol = h.volume_history(hist, 2024)
    assert vol["Q1"].per_game["pass_attempts"] == pytest.approx(30)
    assert vol["Q1"].games_eff == pytest.approx(2)
    av = h.availability(hist, 2024)
    assert av.players["Q1"].played_eff == pytest.approx(2)
    assert av.players["Q1"].games_eff == pytest.approx(4)          # AAA played 4 games in 2023
    env = h.team_environment(hist, 2024)
    assert env.league["points_pg"] == pytest.approx(10)
    assert env.teams["BBB"]["points_pg"] == pytest.approx(10)


def test_recency_weights():
    assert [h.recency_weight(s, 2025) for s in (2024, 2023, 2022, 2021, 2025)] == [1.0, 0.5, 0.25, 0.0, 0.0]
    hist = [qb_game(2023, 1, "Q1", 20, 10), qb_game(2024, 1, "Q1", 20, 20)]
    t = h.priors(hist, 2025)
    # 2024 weight 1 (20/20), 2023 weight 0.5 (10/20): (20 + 5) / (20 + 10)
    assert t.players["Q1"].raw["comp_pct"] == pytest.approx(25 / 30)
    assert t.players["Q1"].opps["comp_pct"] == pytest.approx(30)


# --- shrinkage math ------------------------------------------------------------------

def test_two_player_method_of_moments():
    a = [(5.0, 10.0), (7.0, 10.0)]      # 0.6 over 20
    b = [(2.0, 10.0), (4.0, 10.0)]      # 0.3 over 20
    est = h.eb_strength([a, b])
    # m = 18/40; sigma2 = (0.2 + 0.2) / 2; tau2 = (0.9 - 0.2) / (40 - 800/40)
    assert est["mean"] == pytest.approx(0.45)
    assert est["sigma2"] == pytest.approx(0.2)
    assert est["tau2"] == pytest.approx(0.035)
    assert est["k_mom"] == pytest.approx(0.2 / 0.035)
    k = est["k_mom"]
    assert h.shrink(12, 20, 0.45, k) == pytest.approx((12 + k * 0.45) / (20 + k))
    assert h.shrink(12, 20, 0.45, k) == pytest.approx(0.5667, abs=1e-4)


def test_no_between_player_signal_gives_full_shrinkage():
    same = [[(5.0, 10.0), (5.0, 10.0)], [(5.0, 10.0), (5.0, 10.0)]]
    assert h.eb_strength(same)["k_mom"] == h.K_CAP
    assert h.shrink(10, 20, 0.5, h.K_CAP) == pytest.approx(0.5)


def test_k_floor_caps_reliability_at_year_to_year_correlation():
    k = h.k_floor(100, 0.3)
    assert 100 / (100 + k) == pytest.approx(0.3)
    assert h.k_floor(100, -0.5) == pytest.approx(100 * (1 - h.R_MIN) / h.R_MIN)
    assert h.k_floor(100, float("nan")) == pytest.approx(100 * (1 - h.R_UNKNOWN) / h.R_UNKNOWN)


def test_prior_k_never_below_floor_and_shrunk_rate_between_raw_and_mean():
    hist = []
    for w in range(1, 9):
        hist.append(qb_game(2024, w, "GOOD", 40, 32, ints=0))
        hist.append(qb_game(2024, w, "BAD", 40, 16, ints=2))
    t = h.priors(hist, 2025)
    d = t.detail["QB"]["comp_pct"]
    assert t.k["QB"]["comp_pct"] >= d["k_floor"]
    m = t.pos_mean["QB"]["comp_pct"]
    assert m == pytest.approx(0.6)
    good = t.players["GOOD"].rates["comp_pct"]
    assert m < good < 0.8
    assert 0.4 < t.players["BAD"].rates["comp_pct"] < m


# --- rookie / no-history fallback ----------------------------------------------------

def test_rookie_falls_back_to_position_mean():
    hist = [qb_game(2024, w, "VET", 30, 18) for w in range(1, 5)]
    t = h.priors(hist, 2025)
    v, n, src = h.player_rate(t, "ROOKIE", "QB", "comp_pct")
    assert src == dm.SRC_POSITION and n == 0.0 and v == pytest.approx(0.6)
    v, n, src = h.player_rate(t, "VET", "QB", "comp_pct")
    assert src == dm.SRC_HISTORY and n == pytest.approx(120)
    # a position change is not this position's history
    assert h.player_rate(t, "VET", "RB", "rush_ypc")[2] == dm.SRC_POSITION
    av = h.availability(hist, 2025)
    share, src = h.expected_share(av, "ROOKIE", "QB")
    assert src == dm.SRC_POSITION and share == av.base["QB"]


def test_availability_base_from_regulars_next_season():
    hist = []
    for t in ("AAA", "BBB"):
        hist += [dst_game(s, w, t, "CCC", 20) for s in (2023, 2024) for w in range(1, 11)]
    # a regular in 2023 who played 5 of 10 games in 2024
    hist += [qb_game(2023, w, "Q1", 30, 18) for w in range(1, 11)]
    hist += [qb_game(2024, w, "Q1", 30, 18) for w in range(1, 6)]
    av = h.availability(hist, 2025)
    assert av.base["QB"] == pytest.approx(0.5)
    assert av.base["DEF"] == 1.0
    pa = av.players["Q1"]
    assert pa.played_eff == pytest.approx(5 + 0.5 * 10)
    assert pa.games_eff == pytest.approx(10 + 0.5 * 10)
    assert 0.0 < pa.share <= 1.0
    assert h.expected_share(av, "AAA", "DEF") == (1.0, dm.SRC_HISTORY)


def test_non_opportunity_games_count_against_availability():
    hist = [dst_game(2024, w, "AAA", "BBB", 20) for w in range(1, 5)]
    hist += [qb_game(2024, 1, "BACKUP", 5, 3)]
    hist += [rec(2024, w, "BACKUP", "QB", {"pass_attempts": 0}, played=False) for w in (2, 3, 4)]
    av = h.availability(hist, 2025)
    assert av.players["BACKUP"].raw == pytest.approx(0.25)


# --- rates never divide by zero --------------------------------------------------------

def test_rates_never_divide_by_zero():
    hist = [
        rec(2024, 1, "K0", "K", {s: 0 for s in h._FG_BUCKET_STATS + ("fg_blocked",) + h._XP_ATT}),
        rec(2024, 1, "QB0", "QB", {"pass_attempts": 0, "pass_completions": 0, "sacks_taken": 0,
                                   "rush_attempts": 0, "receptions": 0, "fumbles_lost": 0}, played=False),
        rec(2024, 1, "WR0", "WR", {"targets": 0, "receptions": 0}, played=False),
        rec(2024, 1, "TE_MISSING", "TE", {}),            # nothing OK at all
    ]
    t = h.priors(hist, 2025)
    for key in ("K0", "QB0", "WR0", "TE_MISSING"):
        pp = t.players[key]
        for rate in h.rates_for(pp.pos):
            assert pp.opps[rate.name] == 0.0
            assert pp.raw[rate.name] is None
            assert pp.rates[rate.name] is None        # no population data either
    av = h.availability(hist, 2025)
    assert all(0.0 <= p.share <= 1.0 for p in av.players.values())
    vol = h.volume_history(hist, 2025)
    assert vol["K0"].per_game["fg_attempts"] == 0.0
    env = h.team_environment(hist, 2025)
    assert env.teams == {} and env.league["points_pg"] is None
    assert h.priors([], 2025).players == {}
    assert h.eb_strength([])["mean"] is None
    assert h.eb_strength([[(0.0, 0.0)]])["mean"] is None


def test_kicker_rate_definitions():
    k = {"fg_made_0_29": 1, "fg_missed_0_29": 0, "fg_made_30_39": 1, "fg_missed_30_39": 0,
         "fg_made_40_49": 1, "fg_missed_40_49": 1, "fg_made_50_59": 0, "fg_missed_50_59": 1,
         "fg_made_60_plus": 0, "fg_missed_60_plus": 0, "fg_blocked": 1,
         "xp_made": 3, "xp_missed": 1, "xp_blocked": 0}
    r = rec(2024, 1, "K1", "K", k)
    assert h.game_part(r, h.RATE_BY_NAME["fg_share_40_49"]) == (2.0, 5.0)
    assert h.game_part(r, h.RATE_BY_NAME["fg_miss_40_49"]) == (1.0, 2.0)
    assert h.game_part(r, h.RATE_BY_NAME["fg_miss_60_plus"]) is None
    assert h.game_part(r, h.RATE_BY_NAME["fg_block_rate"]) == (1.0, 6.0)
    assert h.game_part(r, h.RATE_BY_NAME["xp_miss_rate"]) == (1.0, 4.0)
    vol = h.volume_history([r], 2025)
    assert vol["K1"].per_game["fg_attempts"] == 6.0
    assert vol["K1"].per_game["xp_attempts"] == 4.0


def test_missing_stat_drops_only_that_game_from_the_rate():
    a = rec(2024, 1, "W", "WR", {"targets": 10, "receptions": 5, "rec_yards": 50, "rec_tds": 0, "drops": 1})
    b = rec(2024, 2, "W", "WR", {"targets": 10, "receptions": 8, "rec_yards": 90, "rec_tds": 1})  # not charted
    t = h.priors([a, b], 2025)
    assert t.players["W"].opps["drop_rate"] == 10
    assert t.players["W"].opps["catch_rate"] == 20


def test_dst_rates_are_per_game_and_env_reads_opponent_offense():
    hist = [dst_game(2024, 1, "AAA", "BBB", 10, 250), dst_game(2024, 1, "BBB", "AAA", 30, 400)]
    t = h.priors(hist, 2025)
    assert t.players["AAA"].raw["dst_points_allowed"] == 10
    assert t.pos_mean["DEF"]["dst_points_allowed"] == pytest.approx(20)
    env = h.team_environment(hist, 2025)
    # BBB's offense scored the 10 AAA allowed
    assert set(env.teams) == {"AAA", "BBB"}
    assert env.teams["BBB"]["games_eff"] == 1.0
    assert env.teams["BBB"]["points_pg"] < env.teams["AAA"]["points_pg"]


# --- cache -------------------------------------------------------------------------------

def test_load_history_uses_matching_cache(tmp_path, monkeypatch):
    calls = []

    def fake_build(seasons):
        calls.append(list(seasons))
        return [qb_game(seasons[0], 1, "Q1", 30, 15)]

    monkeypatch.setattr(h, "build_history", fake_build)
    monkeypatch.setattr(h, "cache_key", lambda seasons: {"version": h.HISTORY_VERSION,
                                                         "seasons": sorted(seasons), "manifest": "abc"})
    first = h.load_history([2024, 2023], cache_dir=tmp_path)
    again = h.load_history([2023, 2024], cache_dir=tmp_path)
    assert calls == [[2023, 2024]]
    assert again == first
    files = list(tmp_path.glob("history_2023-2024_*.pkl"))
    assert len(files) == 1
    with open(files[0], "rb") as fh:
        assert pickle.load(fh)["key"]["seasons"] == [2023, 2024]
    h.load_history([2023, 2024], refresh=True, cache_dir=tmp_path)
    assert len(calls) == 2
