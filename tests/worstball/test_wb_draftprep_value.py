"""Draft prep: blend (projection x prior -> complete line) and value (ppg, replacement, VALUE).

Synthetic and offline. The only files read are the ruleset and weights
configs, which are code-like configuration, not data.
"""
from __future__ import annotations

import json

import pytest

from leaguepage.worstball import rules
from leaguepage.worstball import scoring
from leaguepage.worstball import stats as st
from leaguepage.worstball.draftprep import blend as bl
from leaguepage.worstball.draftprep import value as va
from leaguepage.worstball.draftprep.model import (
    SRC_BLEND, SRC_HISTORY, SRC_POSITION, SRC_SLEEPER_WEEK, ProjPlayer,
)

CLEAR = rules.RULES_DIR / "candidates" / "clear_v0.6_candidate.json"
OFFICIAL = rules.RULES_DIR / "official_sample.json"


def _official():
    with open(OFFICIAL, encoding="utf-8") as fh:
        return json.load(fh)


def _toy_league(teams=2):
    return {"teams": teams, "lineup": ["QB", "RB", "RB", "WR", "FLEX", "K", "DST"],
            "slot_eligibility": {"QB": ["QB"], "RB": ["RB"], "WR": ["WR"], "TE": ["TE"],
                                 "FLEX": ["RB", "WR", "TE"], "K": ["K"], "DST": ["DEF"]}}


def _p(key, pos, games=17.0, **per_game):
    return ProjPlayer(key=key, pos=pos, name=key, team="AAA", games=games, per_game=dict(per_game))


# --- expected_ppg is the engine, exactly -----------------------------------------------

def test_expected_ppg_matches_engine_on_integer_player_line():
    rs = rules.load_ruleset(CLEAR)
    line = st.make_line(st.PLAYER, "00-TEST", {
        "pass_attempts": 38, "pass_completions": 22, "pass_yards": 241, "pass_interceptions": 2,
        "sacks_taken": 3, "pass_tds": 1, "rush_attempts": 6, "rush_yards": 31, "rush_tds": 1,
        "targets": 2, "receptions": 1, "rec_yards": 7, "drops": 1, "fumbles": 2, "fumbles_lost": 1,
        "two_pt_conversions": 1, "fg_made": 2, "fg_made_40_49": 1, "fg_made_50_59": 1, "fg_missed_30_39": 1,
        "xp_made": 3, "xp_missed": 1})
    engine = scoring.score_line(line, rs, "CHARTED")
    assert engine.total is not None
    player = ProjPlayer(key="00-TEST", pos="QB", name="T", team="AAA", games=17, per_game=dict(line.values))
    assert va.expected_ppg(player, rs) == pytest.approx(float(engine.total), abs=1e-9)


def test_expected_ppg_matches_engine_on_dst_line():
    rs = rules.load_ruleset(CLEAR)
    line = st.make_line(st.DST, "AAA", {"points_allowed": 31, "net_yards_allowed": 402, "def_sacks": 2,
                                         "def_interceptions": 1, "def_tds": 1})
    engine = scoring.score_line(line, rs, "CHARTED")
    player = ProjPlayer(key="AAA", pos="DEF", name="AAA", team="AAA", games=17, per_game=dict(line.values))
    assert va.expected_ppg(player, rs) == pytest.approx(float(engine.total), abs=1e-9)


def test_expected_ppg_is_linear_in_the_line():
    rs = rules.load_ruleset(CLEAR)
    a = _p("a", "WR", targets=8, receptions=5, rec_yards=60)
    b = _p("b", "WR", targets=4, receptions=1, rec_yards=12, rec_tds=1)
    mix = _p("m", "WR", **{k: 0.25 * a.per_game.get(k, 0) + 0.75 * b.per_game.get(k, 0)
                           for k in set(a.per_game) | set(b.per_game)})
    assert va.expected_ppg(mix, rs) == pytest.approx(0.25 * va.expected_ppg(a, rs) + 0.75 * va.expected_ppg(b, rs))


# --- league slots, FLEX, replacement ---------------------------------------------------

def test_league_slots_official_sample():
    assert va.league_slots(_official()) == {"QB": 12, "RB": 24, "WR": 24, "TE": 12, "FLEX": 12, "K": 12, "DEF": 12}
    assert va.flex_slots(_official()) == {"FLEX": ("RB", "WR", "TE")}


def _rows(pos, ppgs, games=17.0):
    return [(_p(f"{pos}{i}", pos, games), x) for i, x in enumerate(ppgs)]


def test_replacement_toy_league_flex_goes_to_best_remaining():
    # 2 teams: 4 RB, 2 WR, 2 FLEX. Dedicated RB 10,9,8,7; WR 20,15. FLEX takes WR 12 and 11,
    # so RB replacement = mean(6,5,4) and WR replacement = mean(2,1).
    rows = (_rows("RB", [10, 9, 8, 7, 6, 5, 4, 3]) + _rows("WR", [20, 15, 12, 11, 2, 1])
            + _rows("QB", [5, 4, 3]) + _rows("K", [1, 2]) + _rows("DEF", [3, 2, 1]))
    r = va.replacement(rows, _toy_league())
    assert r["RB"] == pytest.approx(5.0)
    assert r["WR"] == pytest.approx(1.5)
    assert r["QB"] == pytest.approx(3.0)
    assert r["K"] == pytest.approx(1.0)        # fewer than starters: worst starter
    assert r["DEF"] == pytest.approx(1.0)
    assert r["TE"] == 0.0                       # nobody at all


def test_replacement_flex_goes_to_rbs_when_they_are_better():
    rows = _rows("RB", [10, 9, 8, 7, 6.5, 6.4, 1, 0]) + _rows("WR", [20, 15, 3, 2, 1, 0])
    r = va.replacement(rows, _toy_league())
    assert r["RB"] == pytest.approx((1 + 0) / 2)
    assert r["WR"] == pytest.approx((3 + 2 + 1) / 3)


def test_replacement_ignores_part_timers_like_season_value():
    rows = _rows("RB", [10, 9, 8, 7, 6, 5, 4, 3]) + _rows("WR", [20, 15, 12, 11, 2, 1])
    rows.append((_p("RBX", "RB", games=3.0), 50.0))
    assert va.replacement(rows, _toy_league())["RB"] == pytest.approx(5.0)


def test_position_without_a_slot_has_no_value():
    league = _toy_league()
    league["lineup"] = [s for s in league["lineup"] if s != "K"]
    r = va.replacement(_rows("K", [4, 2]), league)
    assert r["K"] == 4


def test_value_players_value_rank_and_sd():
    rs = rules.load_ruleset(CLEAR)
    # Carries are worth +1.25 and rushing yards -0.25 each under Clear v0.6
    rbs = [_p(f"RB{i}", "RB", games=g, rush_attempts=n, rush_yards=0)
           for i, (n, g) in enumerate([(10, 17), (9, 17), (8, 17), (7, 17), (6, 17), (5, 17), (4, 17), (12, 8)])]
    weights = {"uncertainty": {"RB": 2.0}}
    out = va.value_players(rbs, rs, _toy_league(), weights)
    by = {v.player.key: v for v in out}
    # RB7 (8 of 17 games) is not a regular; dedicated starters 10,9,8,7 carries; FLEX takes 6, 5
    # (no WRs); replacement = mean(4 carries) x 1.25 = 5
    assert by["RB0"].replacement == pytest.approx(5.0)
    assert by["RB0"].ppg == pytest.approx(12.5)
    assert by["RB0"].value == pytest.approx(7.5)
    assert by["RB7"].value == pytest.approx(8 / 17 * (15 - 5))
    assert by["RB7"].value_sd == pytest.approx(2.0 * 8 / 17)
    assert by["RB7"].total == pytest.approx(15 * 8)
    assert [v.rank for v in out] == list(range(1, len(out) + 1))
    assert [v.player.key for v in out][:3] == ["RB0", "RB1", "RB2"]
    assert by["RB7"].rank == 4 and by["RB7"].pos_rank == 4
    assert va.value_board(rbs, rs, _toy_league(), ppg_sd={"RB": 4.0})[0].ppg_sd == 4.0


def test_expected_games_choices():
    assert va.expected_games(17, 0.8) == (pytest.approx(13.6), "projection gp x history availability")
    assert va.expected_games(18, 0.5, 17)[0] == pytest.approx(8.5)    # gp capped at the schedule
    assert va.expected_games(None, 0.5)[0] == pytest.approx(8.5)
    assert va.expected_games(12, None)[0] == 12
    assert va.expected_games(None, None)[0] == 17


# --- blend -----------------------------------------------------------------------------
# Priors use history.py's rate names (see blend's PRIOR CONTRACT).

POS_WR = {"rates": {"catch_rate": 0.6, "rec_ypt": 7.5, "rec_td_rate": 0.04, "fumble_rate": 0.005,
                    "rush_ypc": 5.0, "rush_td_rate": 0.03, "drop_rate": 0.04},
          "volume": {"targets": 4.0, "rush_attempts": 0.3, "pass_attempts": 0.0}, "availability": 0.75}
HIST = {"rates": {"catch_rate": 0.65, "rec_ypt": 8.0, "rec_td_rate": 0.05, "drop_rate": 0.03},
        "volume": {"targets": 7.0, "rush_attempts": 0.5}, "availability": 0.9, "games": 40}
W = {"version": "t", "fitted": False, "groups": {"efficiency": 0.5, "touchdowns": 0.5, "mistakes": 0.3,
                                                 "kicking": 0.3}, "uncertainty": {}}


def _check_complete(p: ProjPlayer):
    stats = st.ALL_STATS[p.entity()]
    assert set(stats) <= set(p.per_game)
    assert set(stats) <= set(p.sources)
    if p.entity() == st.PLAYER:
        uncaught = p.stat("targets_without_reception")
        parts = p.per_game["drops"] + p.per_game["uncatchable_targets"] + p.per_game["catchable_misses"]
        assert parts == pytest.approx(uncaught)
        assert min(p.per_game["drops"], p.per_game["uncatchable_targets"], p.per_game["catchable_misses"]) >= 0
        made = sum(p.per_game[f"fg_made_{b}"] for b in bl.FG_BUCKETS)
        assert made == pytest.approx(p.per_game["fg_made"])
        assert p.per_game["receptions"] <= p.per_game["targets"] + 1e-9
        assert p.per_game["pass_completions"] <= p.per_game["pass_attempts"] + 1e-9
        assert p.per_game["fumbles_lost"] <= p.per_game["fumbles"] + 1e-9
        for s in st.PLAYER_STATS:
            if s not in st.SIGNED_STATS:
                assert p.per_game[s] >= 0, s


def test_blend_projection_volume_with_blended_rates():
    proj = ProjPlayer(key="00-WR", pos="WR", name="W", team="AAA", games=17,
                      per_game={"targets": 9.0, "receptions": 6.3, "rec_yards": 81.0, "rec_tds": 0.45,
                                "fumbles_lost": 0.05},
                      sources={k: SRC_SLEEPER_WEEK for k in ("targets", "receptions", "rec_yards", "rec_tds")})
    out = bl.blend(proj, HIST, POS_WR, W)
    _check_complete(out)
    assert out.per_game["targets"] == 9.0 and out.sources["targets"] == SRC_SLEEPER_WEEK
    # catch rate: 0.5 x 0.7 (projection) + 0.5 x 0.65 (his history)
    assert out.per_game["receptions"] == pytest.approx(9 * (0.5 * 0.7 + 0.5 * 0.65))
    assert out.sources["receptions"] == SRC_BLEND
    assert out.per_game["rec_yards"] == pytest.approx(9 * (0.5 * 9.0 + 0.5 * 8.0))
    assert out.per_game["rec_tds"] == pytest.approx(9 * (0.5 * 0.05 + 0.5 * 0.05))
    # rush volume absent from the projection -> his history
    assert out.per_game["rush_attempts"] == 0.5 and out.sources["rush_attempts"] == SRC_HISTORY
    # rushing efficiency: no rate of his own -> position mean
    assert out.per_game["rush_yards"] == pytest.approx(0.5 * 5.0) and out.sources["rush_yards"] == SRC_POSITION
    # drops: never projected -> his drop rate per target
    assert out.per_game["drops"] == pytest.approx(9 * 0.03) and out.sources["drops"] == SRC_HISTORY
    # lost fumbles: mistakes weight 0.3 on the projection, base = rushes + catches + sacks
    # (the projection's implied rate is over its OWN touches: 6.3 projected catches)
    touches = out.per_game["rush_attempts"] + out.per_game["receptions"]
    assert out.per_game["fumbles_lost"] == pytest.approx(touches * (0.3 * 0.05 / 6.3 + 0.7 * 0.005))
    assert out.per_game["fumbles"] == out.per_game["fumbles_lost"]
    assert out.games == pytest.approx(17 * 0.9)
    assert not any("projection" in f or "history" in f for f in out.flags)


def test_blend_weight_one_and_zero_are_projection_and_history():
    proj = _p("x", "WR", targets=10.0, receptions=8.0)
    one = bl.blend(proj, HIST, POS_WR, {"efficiency": 1.0})
    zero = bl.blend(proj, HIST, POS_WR, {"efficiency": 0.0})
    assert one.per_game["receptions"] == pytest.approx(8.0)
    assert zero.per_game["receptions"] == pytest.approx(10 * 0.65)
    assert zero.sources["receptions"] == SRC_HISTORY


def test_blend_missing_projection_falls_back_to_history():
    proj = ProjPlayer(key="00-NP", pos="WR", name="N", team="AAA", games=0)
    out = bl.blend(proj, HIST, POS_WR, W)
    _check_complete(out)
    assert out.per_game["targets"] == 7.0 and out.sources["targets"] == SRC_HISTORY
    assert out.per_game["receptions"] == pytest.approx(7 * 0.65)
    assert out.sources["receptions"] == SRC_HISTORY
    assert out.games == pytest.approx(17 * 0.9)
    assert any("no projection" in f for f in out.flags)


def test_blend_no_projection_no_history_is_position_and_flagged():
    out = bl.blend(_p("00-NX", "WR", games=0), None, POS_WR, W)
    _check_complete(out)
    assert out.per_game["targets"] == 4.0 and out.sources["targets"] == SRC_POSITION
    assert any("no projection" in f for f in out.flags) and any("no history" in f for f in out.flags)


def test_blend_no_history_uses_position_and_flags():
    out = bl.blend(_p("00-RK", "WR", targets=5.0), None, POS_WR, W)
    _check_complete(out)
    assert out.per_game["receptions"] == pytest.approx(5 * 0.6) and out.sources["receptions"] == SRC_POSITION
    assert any("no history" in f for f in out.flags)
    assert out.games == pytest.approx(17 * 0.75)


def test_blend_thin_history_flag():
    thin = dict(HIST, games=3)
    out = bl.blend(_p("t", "WR", targets=5.0), thin, POS_WR, W)
    assert any("thin history" in f for f in out.flags)


def test_blend_infers_targets_from_projected_catches():
    out = bl.blend(_p("c", "WR", receptions=6.5, rec_yards=80.0), HIST, POS_WR, W)
    assert out.per_game["targets"] == pytest.approx(6.5 / 0.65)
    assert out.sources["targets"] == SRC_BLEND
    assert out.per_game["receptions"] == pytest.approx(6.5)
    assert out.per_game["rec_yards"] == pytest.approx(10 * (0.5 * 8.0 + 0.5 * 8.0))


POS_QB = {"rates": {"comp_pct": 0.64, "pass_ypa": 6.8, "pass_td_rate": 0.045, "int_rate": 0.025,
                    "sack_rate": 0.0625, "fumble_rate": 0.01, "rush_ypc": 4.0, "rush_td_rate": 0.04},
          "volume": {"pass_attempts": 33.0, "rush_attempts": 4.0, "targets": 0.0}, "availability": 0.8}


def test_blend_qb_sacks_from_prior_per_dropback():
    proj = _p("q", "QB", pass_attempts=35.0, pass_completions=23.0, pass_yards=250.0, pass_tds=1.6,
              pass_interceptions=0.6, rush_attempts=5.0, rush_yards=25.0)
    out = bl.blend(proj, None, POS_QB, W)
    _check_complete(out)
    # 0.0625 sacks per dropback = 1/15 per attempt
    assert out.per_game["sacks_taken"] == pytest.approx(35 / 15) and out.sources["sacks_taken"] == SRC_POSITION
    assert out.per_game["pass_completions"] == pytest.approx(35 * (0.5 * 23 / 35 + 0.5 * 0.64))
    assert out.per_game["pass_interceptions"] == pytest.approx(35 * (0.3 * 0.6 / 35 + 0.7 * 0.025))
    assert out.per_game["fumbles_lost"] == pytest.approx((5 + 35 / 15) * 0.01)
    rs = rules.load_ruleset(CLEAR)
    assert isinstance(va.expected_ppg(out, rs), float)


POS_K = {"rates": {"fg_share_0_29": 0.2, "fg_share_30_39": 0.3, "fg_share_40_49": 0.3, "fg_share_50_59": 0.2,
                   "fg_share_60_plus": 0.0, "fg_miss_0_29": 0.02, "fg_miss_30_39": 0.08, "fg_miss_40_49": 0.18,
                   "fg_miss_50_59": 0.32, "fg_miss_60_plus": 0.7, "fg_block_rate": 0.01,
                   "xp_miss_rate": 0.04, "xp_block_rate": 0.01},
         "volume": {"fg_attempts": 1.8, "xp_attempts": 2.2}, "availability": 0.95}


def test_blend_kicker_distance_split_and_blended_make_rate():
    proj = _p("k", "K", fg_made=1.6, fg_missed_40_49=0.4, xp_made=2.3, xp_missed=0.1)
    out = bl.blend(proj, None, POS_K, W)
    _check_complete(out)
    fga = 2.0
    prior_make = 0.99 * (0.2 * 0.98 + 0.3 * 0.92 + 0.3 * 0.82 + 0.2 * 0.68)
    r = 0.3 * 0.8 + 0.7 * prior_make
    assert out.per_game["fg_made"] == pytest.approx(fga * r)
    assert out.per_game["fg_blocked"] == pytest.approx(fga * 0.01)
    missed = sum(out.per_game[f"fg_missed_{b}"] for b in bl.FG_BUCKETS)
    assert out.per_game["fg_made"] + missed + out.per_game["fg_blocked"] == pytest.approx(fga)
    assert out.per_game["fg_made_60_plus"] == 0.0
    miss_rate = {b: out.per_game[f"fg_missed_{b}"] / (fga * 0.99 * POS_K["rates"][f"fg_share_{b}"])
                 for b in ("0_29", "30_39", "40_49", "50_59")}
    assert miss_rate["0_29"] < miss_rate["30_39"] < miss_rate["40_49"] < miss_rate["50_59"]
    xr = 0.3 * (2.3 / 2.4) + 0.7 * 0.95
    assert out.per_game["xp_made"] == pytest.approx(2.4 * xr)
    assert out.per_game["xp_blocked"] == pytest.approx(2.4 * 0.01)
    assert out.per_game["xp_made"] + out.per_game["xp_missed"] + out.per_game["xp_blocked"] == pytest.approx(2.4)


def test_blend_kicker_engine_score_matches_hand_count():
    out = bl.blend(_p("k", "K", games=0), None, POS_K, W)
    rs = rules.load_ruleset(CLEAR)
    coef = {r.stat: float(r.coefficient) for r in rs.rules_for(st.PLAYER, "CHARTED")}
    hand = sum(coef.get(s, 0.0) * v for s, v in out.per_game.items())
    assert va.expected_ppg(out, rs) == pytest.approx(hand)


def test_blend_kicker_without_distance_prior_is_flagged():
    pos_k = {"rates": {}, "volume": {"fg_attempts": 1.8, "xp_attempts": 2.2}}
    out = bl.blend(_p("k", "K", fg_made=1.5, fg_missed_30_39=0.3), None, pos_k, W)
    assert out.per_game["fg_made_30_39"] == pytest.approx(1.5)
    assert out.per_game["fg_missed_30_39"] == pytest.approx(0.3)
    assert any("kick-distance" in f for f in out.flags)
    assert any("extra-point" in f for f in out.flags)


POS_D = {"rates": {"dst_points_allowed": 22.0, "dst_net_yards_allowed": 330.0, "dst_def_sacks": 2.5,
                   "dst_def_interceptions": 0.8, "dst_def_fumble_recoveries": 0.6, "dst_def_tds": 0.1,
                   "dst_st_tds": 0.03, "dst_def_safeties": 0.02, "dst_def_blocked_kicks": 0.05}}


def test_blend_dst():
    proj = ProjPlayer(key="AAA", pos="DEF", name="AAA", team="AAA", games=17,
                      per_game={"points_allowed": 25.0, "def_sacks": 3.0})
    out = bl.blend(proj, None, POS_D, W)
    _check_complete(out)
    assert out.per_game["points_allowed"] == 25.0
    assert out.per_game["net_yards_allowed"] == 330.0 and out.sources["net_yards_allowed"] == SRC_POSITION
    assert out.per_game["def_sacks"] == pytest.approx(0.5 * 3.0 + 0.5 * 2.5)
    assert out.per_game["def_conversion_returns"] == 0.0
    assert out.per_game["games_played"] == 1.0
    assert out.games == 17
    assert not any("no rate anywhere" in f for f in out.flags)


def test_blend_volume_weight_below_one_mixes_volume():
    out = bl.blend(_p("v", "WR", targets=9.0), HIST, POS_WR, {"volume": 0.5})
    assert out.per_game["targets"] == pytest.approx(8.0) and out.sources["targets"] == SRC_BLEND


def test_missing_rate_flagged_only_for_material_volume():
    sliver = bl.blend(_p("s", "WR", targets=6.0, pass_attempts=0.1), HIST, POS_WR, W)
    assert not any("no rate anywhere" in f for f in sliver.flags)
    assert sliver.per_game["pass_completions"] == 0.0
    real = bl.blend(_p("r", "WR", targets=6.0, pass_attempts=2.0), HIST, POS_WR, W)
    assert any("no rate anywhere" in f and "pass_yards" in f for f in real.flags)


def test_blend_all_routes_priors_by_key_and_position():
    players = [_p("a", "WR", targets=6.0), _p("b", "WR", targets=6.0)]
    out = bl.blend_all(players, {"a": HIST}, {"WR": POS_WR}, W)
    # no projected catches, so the catch rate is the prior alone: his own, else the position's
    assert out[0].sources["receptions"] == SRC_HISTORY and out[1].sources["receptions"] == SRC_POSITION
    assert out[0].per_game["receptions"] == pytest.approx(6 * 0.65)
    assert out[1].per_game["receptions"] == pytest.approx(6 * 0.6)


def test_history_adapters_build_the_prior_contract():
    from leaguepage.worstball.draftprep import history as hi
    table = hi.PriorTable(as_of=2026, seasons=[2025], pos_mean={"WR": {"catch_rate": 0.6, "drop_rate": None}},
                          k={}, detail={}, players={
                              "00-A": hi.PlayerPrior("00-A", "WR", "A", "AAA", rates={"catch_rate": 0.7,
                                                                                      "rec_ypt": 8.0},
                                                     opps={"catch_rate": 50.0, "rec_ypt": 0.0})})
    avail = hi.AvailTable(as_of=2026, base={"WR": 0.8}, k={}, detail={},
                          players={"00-A": hi.PlayerAvail("00-A", "WR", 0.9, 17.0, 15.0, 15 / 17)})
    vols = {"00-A": hi.PlayerVolume("00-A", "WR", "A", "AAA", 12.0, {"targets": 6.0})}
    pp = bl.player_prior("00-A", "WR", table, avail, vols)
    assert pp == {"rates": {"catch_rate": 0.7}, "volume": {"targets": 6.0}, "games": 12.0, "availability": 0.9}
    assert bl.player_prior("00-A", "RB", table, avail, vols) is None     # history at another position
    assert bl.player_prior("00-Z", "WR", table, avail, vols) is None
    pos = bl.position_prior("WR", table, avail)
    assert pos == {"rates": {"catch_rate": 0.6}, "volume": {}, "games": None, "availability": 0.8}
    out = bl.blend(_p("00-A", "WR", targets=6.0), pp, pos, W)
    assert out.sources["receptions"] == SRC_HISTORY and out.games == pytest.approx(17 * 0.9)


# --- weights file ----------------------------------------------------------------------

def test_weights_file_loads_and_is_valid():
    # the checked-in file is rewritten by `draft_prep_worstball.py backtest --fit`,
    # so check its shape, not particular values
    w = bl.load_weights()
    assert isinstance(w["fitted"], bool)
    assert set(bl.GROUPS) <= set(w["groups"])
    assert set(w["uncertainty"]) == {"QB", "RB", "WR", "TE", "K", "DEF"}
    assert "provenance" in w and "note" in w
    g = bl.group_weights(w)
    assert set(bl.DEFAULT_GROUPS) <= set(g) and all(0.0 <= v <= 1.0 for v in g.values())


def test_weights_file_rejects_bad_share(tmp_path):
    bad = {"version": "x", "fitted": False, "groups": {"efficiency": 1.5, "touchdowns": 0.5, "mistakes": 0.3,
                                                        "kicking": 0.3},
           "uncertainty": {p: 1.0 for p in ("QB", "RB", "WR", "TE", "K", "DEF")}}
    path = tmp_path / "w.json"
    path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(bl.BlendError):
        bl.load_weights(path)


def test_end_to_end_blend_then_value_on_official_format():
    rs = rules.load_ruleset(CLEAR)
    players = [bl.blend(_p(f"WR{i}", "WR", targets=float(t)), HIST, POS_WR, W) for i, t in enumerate(range(3, 40))]
    board = va.value_players(players, rs, _official(), bl.load_weights())
    assert len(board) == len(players)
    assert all(v.replacement == board[0].replacement for v in board)
    assert board[0].value > board[-1].value
    assert [v.pos_rank for v in board] == list(range(1, len(board) + 1))


# --- review fixes: kneel-downs and kick attempts --------------------------------------

KNEELS = {"per_pass_attempt": 0.02, "yards_per_kneel": -1.1}


def _qb(rush_attempts, rush_yards, src=SRC_SLEEPER_WEEK):
    pg = {"pass_attempts": 34.0, "pass_completions": 22.0, "pass_yards": 240.0, "pass_interceptions": 0.8,
          "sacks_taken": 2.2, "rush_attempts": rush_attempts, "rush_yards": rush_yards}
    return ProjPlayer(key="QB1", pos="QB", name="QB1", team="AAA", games=0.0, per_game=pg,
                      sources={k: src for k in pg})


def test_qb_projection_with_kneels_scores_like_the_engine_line():
    # Regression: Sleeper's QB rush_att/rush_yd include kneel-downs, the engine's
    # rush_attempts/rush_yards do not; left in, they paid every QB ~0.6 phantom carries.
    rs = rules.load_ruleset(CLEAR)
    kneels = KNEELS["per_pass_attempt"] * 34.0
    engine = _qb(3.0, 18.0)
    sleeper = _qb(3.0 + kneels, 18.0 + kneels * KNEELS["yards_per_kneel"])
    w = {g: 1.0 for g in ("efficiency", "touchdowns", "mistakes", "kicking", "volume")}
    pos = {"rates": {}, "kneels": KNEELS}
    out = bl.blend(sleeper, None, pos, w)
    assert out.per_game["rush_attempts"] == pytest.approx(3.0)
    assert out.per_game["rush_yards"] == pytest.approx(18.0)
    ref = bl.blend(engine, None, {"rates": {}}, w)
    assert va.expected_ppg(out, rs) == pytest.approx(va.expected_ppg(ref, rs))
    # without the deduction the same projection scores higher (carries pay under clear_v0.6)
    assert va.expected_ppg(bl.blend(sleeper, None, {"rates": {}}, w), rs) > va.expected_ppg(out, rs)


def test_kneel_removal_only_touches_sleeper_qb_carries():
    assert bl.remove_kneels(_qb(3.0, 18.0, src=SRC_HISTORY), KNEELS).per_game["rush_attempts"] == 3.0
    rb = ProjPlayer(key="RB1", pos="RB", name="RB1", team="AAA", games=0.0, per_game={"rush_attempts": 15.0},
                    sources={"rush_attempts": SRC_SLEEPER_WEEK})
    assert bl.remove_kneels(rb, KNEELS) is rb
    # a backup's sliver of carries never goes negative
    tiny = bl.remove_kneels(_qb(0.1, 0.5), KNEELS)
    assert tiny.per_game["rush_attempts"] == 0.0
    assert bl.position_prior("QB", kneels=KNEELS)["kneels"] == KNEELS
    assert "kneels" not in bl.position_prior("RB", kneels=KNEELS)


def test_kicker_attempts_come_from_projected_fga_not_makes_plus_listed_misses():
    # Regression: 2026 week-1 rows carry fgm (50+ makes included) but no
    # fgm_50p/fgmiss_50p, so makes + listed misses undercounted attempts by 11%
    # and pushed the implied make rate from .85 to .95.
    from leaguepage.worstball.draftprep import projections as pj
    row = {"player_id": "300", "team": "AAA", "last_modified": 1,
           "player": {"first_name": "K", "last_name": "K", "position": "K", "team": "AAA"},
           "stats": {"gp": 1.0, "fga": 1.99, "fgm": 1.64, "fgm_0_19": 0.05, "fgm_20_29": 0.25, "fgm_30_39": 0.45,
                     "fgm_40_49": 0.4, "fgmiss_30_39": 0.04, "fgmiss_40_49": 0.08, "xpa": 2.52, "xpm": 2.4,
                     "xpmiss": 0.12}}
    [k] = pj.from_sleeper([row], weekly=True, sleeper_to_gsis={"300": "G3"}, season=2026)
    assert k.per_game["fg_attempts"] == pytest.approx(1.99) and k.per_game["xp_attempts"] == pytest.approx(2.52)
    shares = {f"fg_share_{b}": 0.2 for b in bl.FG_BUCKETS}
    misses = {f"fg_miss_{b}": 0.1 for b in bl.FG_BUCKETS}
    prior = {"rates": {**shares, **misses, "fg_block_rate": 0.0, "xp_miss_rate": 0.0, "xp_block_rate": 0.0},
             "volume": {"fg_attempts": 3.0, "xp_attempts": 2.0}, "games": 30, "availability": 0.9}
    out = bl.blend(k, prior, {"rates": {}}, {"volume": 1.0, "kicking": 1.0})
    made = out.per_game["fg_made"]
    missed = sum(out.per_game[f"fg_missed_{b}"] for b in bl.FG_BUCKETS)
    assert made + missed + out.per_game["fg_blocked"] == pytest.approx(1.99)
    assert made / 1.99 == pytest.approx(1.64 / 1.99)
    # with no fga the parts are still the fallback
    del row["stats"]["fga"]
    [k2] = pj.from_sleeper([row], weekly=True, sleeper_to_gsis={"300": "G3"}, season=2026)
    assert "fg_attempts" not in k2.per_game
    assert bl._proj_volume(k2, "fg_attempts") == pytest.approx(1.64 + 0.04 + 0.08)
