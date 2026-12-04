"""Draft-prep integration: snapshot -> Preseason, history -> board, the
common-pool backtest metric and the CLI's graceful refusals. Synthetic and
offline: snapshots live in tmp_path, identity resolution and the schedule are
stubbed, history records are made up."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from leaguepage.worstball import rules
from leaguepage.worstball.draftprep import backtest as bt
from leaguepage.worstball.draftprep import history as hi
from leaguepage.worstball.draftprep import pipeline as pl
from leaguepage.worstball.draftprep import projections as pj
from leaguepage.worstball.draftprep import sources as so
from leaguepage.worstball.draftprep.model import SRC_SLEEPER_WEEK, ProjPlayer

LEAGUE = {"teams": 2, "lineup": ["QB", "RB", "WR", "TE", "FLEX", "K", "DST"],
          "slot_eligibility": {"QB": ["QB"], "RB": ["RB"], "WR": ["WR"], "TE": ["TE"],
                               "FLEX": ["RB", "WR", "TE"], "K": ["K"], "DST": ["DEF"]}}


def ruleset():
    def rule(rid, stat, entity, coef):
        return {"id": rid, "stat": stat, "entity": entity, "coefficient": coef,
                "category": "opportunity_credit", "tier": "CORE"}
    return rules.ruleset_from_dict({"ruleset_id": "synthetic", "version": "1", "rules": [
        rule("pa", "pass_attempts", "player", "0.10"),
        rule("int", "pass_interceptions", "player", "2.00"),
        rule("ra", "rush_attempts", "player", "0.10"),
        rule("tg", "targets", "player", "0.10"),
        rule("fgm", "fg_missed_40_49", "player", "1.00"),
        rule("dpa", "points_allowed", "dst", "0.10"),
    ]})


# --- snapshot -> Preseason ---------------------------------------------------------

def row(sid, pos, stats, team="AAA", lm=1_700_000_000_000):
    return {"player_id": sid, "season": "2025", "week": 1, "company": "rotowire", "category": "proj",
            "team": team, "last_modified": lm,
            "player": {"first_name": f"P{sid}", "last_name": pos, "position": pos, "team": team},
            "stats": stats}


def week_rows(n_extra=0):
    rows = [row("1", "QB", {"gp": 1.0, "pass_att": 35.0, "pass_cmp": 22.0, "pass_int": 1.0,
                            "pts_half_ppr": 18.0, "adp_dd_ppr": 40.0}),
            row("2", "RB", {"gp": 1.0, "rush_att": 15.0, "rec_tgt": 3.0, "rec": 2.0, "pts_half_ppr": 11.0,
                            "adp_dd_ppr": 10.0}),
            row("3", "WR", {"adp_dd_ppr": 999.0}),     # placeholder: dropped
            row("9", "DEF", {"pts_allow": 21.0, "yds_allow": 330.0, "sack": 2.5, "pts_half_ppr": 7.0}, team="BBB")]
    rows += [row(str(100 + i), "WR", {"gp": 1.0, "rec_tgt": 5.0, "rec": 3.0, "pts_half_ppr": 6.0})
             for i in range(n_extra)]
    return rows


@pytest.fixture
def stubbed(monkeypatch):
    def fake_resolve(ids, season, **kw):
        return pj.Resolution(gsis={sid: f"00-{sid}" for sid in ids}, notes={}, method="exact")
    monkeypatch.setattr(pj, "resolve_sleeper_ids", fake_resolve)
    monkeypatch.setattr(pl, "week1_cutoff", lambda season, *a, **k: f"{season}-09-15T23:59:59+00:00")
    monkeypatch.setattr(pl, "week1_kickoff", lambda season, *a, **k: f"{season}-09-04T00:00:00+00:00")


def test_load_preseason_builds_a_guardable_week1_set(tmp_path, stubbed, monkeypatch):
    monkeypatch.setattr(pj.idn, "dst_team", lambda sid: "BBB" if sid == "9" else None)
    so.save_snapshot(so.KIND_SLEEPER_PROJ, 2025, week_rows(), week=1, retrieved_at="2026-12-01T00:00:00Z",
                     root=tmp_path)
    pre, meta = pl.load_preseason(2025, root=tmp_path, ecr_path=tmp_path / "none.json", min_projected=1,
                                  history=[])
    assert pre.retrospective and pre.widened       # fetched Dec 2026, after the 2025 kickoff
    keys = {p.key: p for p in pre.players}
    assert set(keys) == {"00-1", "00-2", "BBB"}
    assert pre.week == 1 and pre.season == 2025 and pre.cutoff == "2025-09-15T23:59:59+00:00"
    assert pre.half_ppr == {"00-1": 18.0, "00-2": 11.0, "BBB": 7.0}
    # no half-PPR ADP in weekly rows: the PPR order fills in, and the note says so
    assert keys["00-1"].adp == 40.0 and "adp_dd_ppr" in meta["adp"]
    assert pre.last_modified.startswith("2023-11-14")
    assert all(src == SRC_SLEEPER_WEEK for p in pre.players for src in p.sources.values())
    bt.guard_preseason(pre, 2025)


def test_load_preseason_refuses_placeholders_and_missing(tmp_path, stubbed):
    so.save_snapshot(so.KIND_SLEEPER_PROJ, 2027, [row("3", "WR", {"gp": 17.0, "adp_half_ppr": 30.0})],
                     retrieved_at="2026-12-01T00:00:00Z", root=tmp_path)
    with pytest.raises(pl.PlaceholderProjections):
        pl.load_preseason(2027, source="season", root=tmp_path, ecr_path=tmp_path / "none.json")
    with pytest.raises(LookupError):
        pl.load_preseason(2026, source="week1", root=tmp_path)


def test_load_preseason_as_of_picks_the_older_snapshot(tmp_path, stubbed):
    so.save_snapshot(so.KIND_SLEEPER_PROJ, 2025, week_rows(), week=1, retrieved_at="2025-08-01T00:00:00Z",
                     root=tmp_path)
    so.save_snapshot(so.KIND_SLEEPER_PROJ, 2025, week_rows(n_extra=2), week=1,
                     retrieved_at="2025-09-01T00:00:00Z", root=tmp_path)
    old, _ = pl.load_preseason(2025, as_of=datetime(2025, 8, 15, tzinfo=timezone.utc), root=tmp_path,
                               ecr_path=tmp_path / "none.json", min_projected=1)
    new, _ = pl.load_preseason(2025, root=tmp_path, ecr_path=tmp_path / "none.json", min_projected=1)
    assert len(new.players) == len(old.players) + 2


def test_week1_cutoff_from_schedule():
    sched = {"a": {"season": "2025", "game_type": "REG", "week": "1", "gameday": "2025-09-04"},
             "b": {"season": "2025", "game_type": "REG", "week": "1", "gameday": "2025-09-08"},
             "c": {"season": "2025", "game_type": "REG", "week": "2", "gameday": "2025-09-14"},
             "d": {"season": "2025", "game_type": "PRE", "week": "1", "gameday": "2025-09-20"}}
    assert pl.week1_cutoff(2025, sched, days=7) == "2025-09-15T23:59:59+00:00"
    assert pl.week1_cutoff(2030, sched) is None
    assert pl.week1_kickoff(2025, sched) == "2025-09-04T00:00:00+00:00"
    assert pl.week1_kickoff(2030, sched) is None


def test_late_rows_fail_the_guard():
    pre = bt.Preseason(2025, 1, [], last_modified="2025-10-06T15:45:02+00:00", cutoff="2025-09-15T23:59:59+00:00")
    with pytest.raises(bt.LeakageError):
        bt.guard_preseason(pre, 2025)


# --- history -> board --------------------------------------------------------------

def rec(season, week, key, pos, stats, team="AAA", opp="BBB"):
    return hi.HistRec(season, week, key, pos, team, opp, key, dict(stats), True)


def synthetic_history():
    out = []
    for season in (2023, 2024):
        for w in range(1, 9):
            out.append(rec(season, w, "QB1", "QB", {"pass_attempts": 35, "pass_completions": 22,
                                                     "pass_interceptions": 1 + (w % 2), "sacks_taken": 2,
                                                     "rush_attempts": 3}))
            out.append(rec(season, w, "QB2", "QB", {"pass_attempts": 30, "pass_completions": 20,
                                                     "pass_interceptions": w % 2, "sacks_taken": 1,
                                                     "rush_attempts": 2}, team="BBB"))
            for i, t in enumerate(("AAA", "BBB")):
                out.append(rec(season, w, f"RB{i}", "RB", {"rush_attempts": 15 - 3 * i, "targets": 3,
                                                          "receptions": 2}, team=t))
                out.append(rec(season, w, f"WR{i}", "WR", {"targets": 8 - 2 * i, "receptions": 5}, team=t))
                out.append(rec(season, w, f"TE{i}", "TE", {"targets": 5 - i, "receptions": 3}, team=t))
                out.append(rec(season, w, f"K{i}", "K", {"fg_made_30_39": 1, "fg_made_40_49": 1,
                                                        "fg_missed_40_49": i, "xp_made": 2}, team=t))
                out.append(rec(season, w, t, "DEF", {"points_allowed": 20 + 4 * i, "net_yards_allowed": 320},
                               team=t, opp="BBB" if t == "AAA" else "AAA"))
    return out


def players_2025():
    def p(key, pos, team, **pg):
        return ProjPlayer(key=key, pos=pos, name=key, team=team, games=0.0, per_game=pg,
                          sources={k: SRC_SLEEPER_WEEK for k in pg})
    return [p("QB1", "QB", "AAA", pass_attempts=36.0, pass_completions=23.0, pass_interceptions=1.0),
            p("QB2", "QB", "BBB", pass_attempts=28.0, pass_completions=19.0, pass_interceptions=0.5),
            p("QB3", "QB", "CCC", pass_attempts=33.0, pass_completions=20.0),       # rookie: no history
            *[p(f"RB{i}", "RB", "AAA", rush_attempts=16.0 - 4 * i, targets=3.0, receptions=2.0) for i in range(3)],
            *[p(f"WR{i}", "WR", "AAA", targets=8.0 - i, receptions=5.0) for i in range(4)],
            *[p(f"TE{i}", "TE", "AAA", targets=5.0 - i, receptions=3.0) for i in range(3)],
            p("K0", "K", "AAA", fg_made=2.0, xp_made=2.0), p("K1", "K", "BBB", fg_made=1.5, xp_made=2.0),
            p("AAA", "DEF", "AAA", points_allowed=19.0), p("BBB", "DEF", "BBB", points_allowed=25.0)]


def test_build_board_end_to_end():
    hist = synthetic_history()
    board = pl.build_board(players_2025(), hist, ruleset(), LEAGUE, {"efficiency": 0.5},
                           {"QB": 1.0, "RB": 1.0, "WR": 1.0, "TE": 1.0, "K": 1.0, "DEF": 1.0}, season=2025)
    assert len(board) == len(players_2025())
    assert [v.rank for v in board] == list(range(1, len(board) + 1))
    assert all(v.tier >= 1 and v.pos_tier >= 1 for v in board)
    by = {v.player.key: v for v in board}
    # the interception-prone volume QB beats the careful one under a mistakes-and-volume ruleset
    assert by["QB1"].ppg > by["QB2"].ppg
    assert by["BBB"].ppg > by["AAA"].ppg                 # more points allowed
    assert any("no history" in f for f in by["QB3"].player.flags)
    # a weekly row has no gp, so games are the full season x history availability
    assert 0 < by["QB1"].player.games <= 17
    assert by["AAA"].player.games == 17.0



def test_prior_context_is_cached_per_history_list():
    hist = synthetic_history()
    a = pl.prior_context(hist, 2025)
    assert pl.prior_context(hist, 2025) is a
    assert pl.prior_context(list(hist), 2025) is not a


def test_default_build_board_is_the_pipeline_and_runs_in_a_backtest():
    hist = synthetic_history()
    board = bt.default_build_board(players_2025(), hist, ruleset(), LEAGUE, {"volume": 1.0}, season=2025)
    assert board and all(v.tier >= 1 for v in board)


# --- blend regressions found in integration ------------------------------------------

def test_implied_rate_uses_the_projections_own_volume_when_volume_is_blended():
    # Regression: with volume share 0 the line takes history's volume, but the
    # projection's yards-per-carry must still be its yards over ITS carries
    # (it was divided by the blended volume, turning 4.5 ypc into 9).
    from leaguepage.worstball.draftprep import blend
    proj = ProjPlayer(key="RB1", pos="RB", name="RB1", team="AAA", games=0.0,
                      per_game={"rush_attempts": 20.0, "rush_yards": 90.0},
                      sources={"rush_attempts": SRC_SLEEPER_WEEK, "rush_yards": SRC_SLEEPER_WEEK})
    prior = {"rates": {"rush_ypc": 4.0}, "volume": {"rush_attempts": 10.0}, "games": 30, "availability": 0.8}
    out = blend.blend(proj, prior, {"rates": {}}, {"volume": 0.0, "efficiency": 1.0})
    assert out.per_game["rush_attempts"] == pytest.approx(10.0)
    assert out.per_game["rush_yards"] == pytest.approx(45.0)      # 4.5 ypc x 10 carries


def test_kick_make_rate_uses_the_projections_own_attempts():
    from leaguepage.worstball.draftprep import blend
    proj = ProjPlayer(key="K1", pos="K", name="K1", team="AAA", games=0.0,
                      per_game={"fg_made": 0.9, "fg_missed_40_49": 0.1, "xp_made": 1.0},
                      sources={"fg_made": SRC_SLEEPER_WEEK, "fg_missed_40_49": SRC_SLEEPER_WEEK,
                               "xp_made": SRC_SLEEPER_WEEK})
    shares = {f"fg_share_{b}": 0.2 for b in blend.FG_BUCKETS}
    misses = {f"fg_miss_{b}": 0.1 for b in blend.FG_BUCKETS}
    prior = {"rates": {**shares, **misses, "fg_block_rate": 0.0, "xp_miss_rate": 0.0, "xp_block_rate": 0.0},
             "volume": {"fg_attempts": 3.0, "xp_attempts": 2.0}, "games": 30, "availability": 0.9}
    out = blend.blend(proj, prior, {"rates": {}}, {"volume": 0.0, "kicking": 1.0})
    # history's 3 attempts at the projection's 90% make rate, not 0.9 / 3 = 30%
    assert out.per_game["fg_made"] == pytest.approx(2.7)
    assert out.per_game["xp_made"] == pytest.approx(2.0)


def test_thin_projected_volume_does_not_imply_a_rate():
    # Regression: 0.25 projected lost fumbles on 0.5 projected touches (a returner)
    # implied 0.5 lost per touch; below MATERIAL_VOLUME the prior rate is used.
    from leaguepage.worstball.draftprep import blend
    proj = ProjPlayer(key="RB9", pos="RB", name="RB9", team="AAA", games=0.0,
                      per_game={"rush_attempts": 0.25, "receptions": 0.25, "targets": 0.5, "fumbles_lost": 0.25},
                      sources={k: SRC_SLEEPER_WEEK for k in ("rush_attempts", "receptions", "targets",
                                                              "fumbles_lost")})
    prior = {"rates": {"fumble_rate": 0.01, "catch_rate": 0.5}, "volume": {}, "games": 30, "availability": 0.8}
    out = blend.blend(proj, prior, {"rates": {}}, {"mistakes": 1.0})
    touches = out.per_game["rush_attempts"] + out.per_game["receptions"]
    assert out.per_game["fumbles_lost"] == pytest.approx(0.01 * touches)


def test_dst_volume_has_its_own_share_defaulting_to_volume():
    from leaguepage.worstball.draftprep import blend
    assert blend.group_weights({"volume": 0.25})["dst_volume"] == 0.25
    assert blend.group_weights({"volume": 0.25, "dst_volume": 1.0})["dst_volume"] == 1.0
    proj = ProjPlayer(key="AAA", pos="DEF", name="AAA", team="AAA", games=0.0,
                      per_game={"points_allowed": 30.0}, sources={"points_allowed": SRC_SLEEPER_WEEK})
    prior = {"rates": {"dst_points_allowed": 20.0}, "volume": {}, "games": 17, "availability": 1.0}
    rb = ProjPlayer(key="RB1", pos="RB", name="RB1", team="AAA", games=0.0, per_game={"rush_attempts": 20.0},
                    sources={"rush_attempts": SRC_SLEEPER_WEEK})
    w = {"volume": 1.0, "dst_volume": 0.0}
    assert blend.blend(proj, prior, {"rates": {}}, w).per_game["points_allowed"] == pytest.approx(20.0)
    rb_prior = {"rates": {}, "volume": {"rush_attempts": 10.0}, "games": 30, "availability": 0.8}
    assert blend.blend(rb, rb_prior, {"rates": {}}, w).per_game["rush_attempts"] == pytest.approx(20.0)


# --- common-pool metric ------------------------------------------------------------

def test_common_pool_avoids_the_union_pool_selection_bias():
    # predictions are noise-free but weakly informative: half the realised
    # stars sit low on the board. The union pool adds outcome-selected players
    # and can rank a decent order below zero; the common pool grades everyone.
    keys = [f"p{i}" for i in range(40)]
    pred = {k: ("WR", float(40 - i)) for i, k in enumerate(keys)}
    real = {k: {"pid": k, "pos": "WR", "value": float((40 - i) if i % 2 == 0 else i)} for i, k in enumerate(keys)}
    uni = {k: "WR" for k in keys}
    m = bt.evaluate_order(pred, real, {"WR": 10}, uni)
    assert m["WR"]["n_common"] == 40
    assert m["mean_pos_spearman_common"] == m["WR"]["spearman_common"]
    assert m["WR"]["spearman_common"] > m["WR"]["spearman"]
    assert bt._objective(m) == m["mean_pos_spearman_common"]
    assert bt._objective({"mean_pos_spearman": 0.3}) == 0.3


def test_pooled_means_per_method():
    res = [{"board": {"WR": {"spearman_common": 0.2}, "mean_pos_spearman_common": 0.2},
            "baselines": {"adp": {"WR": {"spearman_common": -0.1}}, "half_ppr": None}},
           {"board": {"WR": {"spearman_common": 0.4}, "mean_pos_spearman_common": 0.4}, "baselines": {}}]
    out = bt.pooled(res)
    assert out["board"]["WR"]["spearman_common"] == pytest.approx(0.3)
    assert out["board"]["WR"]["seasons"] == 2
    assert out["board"]["mean_pos_spearman_common"]["value"] == pytest.approx(0.3)
    assert out["adp"]["WR"]["seasons"] == 1 and "half_ppr" not in out


# --- CLI ---------------------------------------------------------------------------

def test_cli_helpers_and_board_refuses_placeholders(monkeypatch, capsys):
    import scripts.draft_prep_worstball as cli
    assert cli.parse_seasons("2023-2026") == [2023, 2024, 2025, 2026]
    assert cli.parse_seasons("2026,2024") == [2024, 2026]
    assert cli.slug("candidates/clear_v0.6_candidate") == "clear-v0.6-candidate"

    def placeholder(*a, **k):
        raise pl.PlaceholderProjections("only placeholders")
    monkeypatch.setattr(cli.pl, "load_preseason", placeholder)
    monkeypatch.setattr(cli.pl, "load_ruleset", lambda name: ruleset())
    monkeypatch.setattr(cli.pl, "load_league", lambda name: LEAGUE)
    rc = cli.main(["board", "--season", "2027", "--ruleset", "x"])
    assert rc == 2 and "only placeholders" in capsys.readouterr().out


def test_load_ruleset_and_league_resolve_names():
    rs = pl.load_ruleset("clear_v0.6_candidate")
    assert rs.key == pl.load_ruleset("candidates/clear_v0.6_candidate").key
    assert pl.load_league("official_sample")["sleeper"]["total_rosters"] == 12
    with pytest.raises(FileNotFoundError):
        pl.load_ruleset("no_such_ruleset")


def test_write_weights_output_feeds_the_board(tmp_path):
    from leaguepage.worstball.draftprep import blend
    fit = {"weights": {"volume": 0.75, "efficiency": 0.25, "mistakes": 0.0}, "ppg_sd": {"QB": 2.5, "K": None},
           "seasons": [2024, 2025], "objective": "x", "objective_value": 0.2, "loso": [], "loso_mean_held_out": None,
           "method": bt.METHOD, "groups": ["volume", "efficiency", "mistakes"], "grid": [0, 1],
           "ppg_sd_basis": "held-out", "n_residuals": {}, "ruleset": {"key": "k", "fingerprint": "f"},
           "sources": {}, "metrics": {}}
    path = tmp_path / "weights.json"
    path.write_text(json.dumps({"version": "old", "fitted": False, "groups": {"touchdowns": 0.9},
                                "uncertainty": {"QB": 3.0, "RB": 2.0, "WR": 2.0, "TE": 1.0, "K": 1.0, "DEF": 1.0}}),
                    encoding="utf-8")
    bt.write_weights(path, fit)
    w = blend.load_weights(path)
    g = blend.group_weights(w)
    # searched groups fitted; the rest are the defaults the fit actually used, not the stale file value
    assert g["volume"] == 0.75 and g["mistakes"] == 0.0 and g["touchdowns"] == blend.DEFAULT_GROUPS["touchdowns"]
    assert w["uncertainty"]["QB"] == 2.5 and w["uncertainty"]["K"] == 1.0 and w["fitted"] is True


# --- review fixes: as-of honesty ------------------------------------------------------

def test_build_board_needs_the_season_and_refuses_planted_future_history():
    # Regression: build_board inferred the season from the history, so planted
    # 2025/2026 records silently turned a 2025 board into a 2027 one.
    hist = synthetic_history()
    with pytest.raises(TypeError):
        pl.build_board(players_2025(), hist, ruleset(), LEAGUE, {"volume": 1.0})
    planted = hist + [rec(2025, 1, "QB1", "QB", {"pass_attempts": 60}), rec(2026, 1, "QB1", "QB", {})]
    with pytest.raises(bt.LeakageError, match="2025, 2026"):
        pl.build_board(players_2025(), planted, ruleset(), LEAGUE, {"volume": 1.0}, season=2025)
    with pytest.raises(bt.LeakageError):
        bt.default_build_board(players_2025(), planted, ruleset(), LEAGUE, {"volume": 1.0}, season=2025)


def test_prior_cache_misses_after_an_in_place_swap():
    # Regression: the cache checked only identity and length, so swapping a
    # record in place (same list, same length) served stale priors.
    hist = synthetic_history()
    a = pl.prior_context(hist, 2025)
    hist[0] = rec(2024, 1, "QB1", "QB", {"pass_attempts": 99, "pass_completions": 1, "pass_interceptions": 9})
    b = pl.prior_context(hist, 2025)
    assert b is not a
    assert pl.prior_context(hist, 2025) is b
    assert b.kneels["games"] > 0 and "kneels" in b.pos_priors["QB"]


def test_guard_refuses_an_undated_week1_set_unless_accepted():
    # Regression: with no schedule the cutoff was None and the late-row check silently passed.
    pre = bt.Preseason(2025, 1, [], last_modified="2025-09-09T03:00:00+00:00", cutoff=None)
    with pytest.raises(bt.LeakageError, match="cannot be dated"):
        bt.guard_preseason(pre, 2025)
    pre.allow_late = True
    assert bt.guard_preseason(pre, 2025) is pre


def _pool_history():
    out = []
    for w in range(1, 7):
        out.append(rec(2024, w, "QB1", "QB", {"pass_attempts": 35, "rush_attempts": 3}))
        out.append(rec(2024, w, "QBX", "QB", {"pass_attempts": 30, "rush_attempts": 2}, team="BBB"))   # hurt in 2025
        out.append(rec(2024, w, "FBT", "TE", {"targets": 4, "receptions": 3}))                       # charted TE
        out.append(rec(2024, w, "RB0", "RB", {"rush_attempts": 15, "targets": 3, "receptions": 2}))
        out.append(rec(2024, w, "AAA", "DEF", {"points_allowed": 20}))
    return out


def _week1_set(retrospective):
    def p(key, pos, **pg):
        return ProjPlayer(key=key, pos=pos, name=key, team="AAA", games=0.0, per_game=pg,
                          sources={k: SRC_SLEEPER_WEEK for k in pg})
    players = [p("QB1", "QB", pass_attempts=35.0), p("FBT", "RB", rush_attempts=1.0),
               p("RB0", "RB", rush_attempts=15.0)]
    return bt.Preseason(2025, 1, players, kickoff="2025-09-04T00:00:00+00:00", retrospective=retrospective,
                        extra_adp={"QBX": 150.0}, last_modified="2025-09-09T03:00:00+00:00",
                        cutoff="2025-09-15T23:59:59+00:00")


def test_prepare_pool_adds_week1_absent_regulars_and_uses_charted_positions():
    # Regression: the week-1 set (board pool AND grading universe) held only the
    # players Sleeper projected for week 1, which knows week-1 inactives; and
    # positions came from fetch-time (Dec 2026) metadata.
    pre = _week1_set(retrospective=True)
    with pytest.raises(bt.LeakageError, match="widened"):
        bt.guard_preseason(pre, 2025)
    summary = pl.prepare_pool(pre, _pool_history())
    by = {p.key: p for p in pre.players}
    assert summary["added_absent"] == {"QB": 1} and pre.added == {"QBX"} and pre.widened
    assert by["QBX"].per_game == {} and by["QBX"].adp == 150.0 and pl.ABSENT_FLAG in by["QBX"].flags
    assert by["FBT"].pos == "TE" and any("charted TE" in f for f in by["FBT"].flags)
    assert bt.guard_preseason(pre, 2025) is pre
    assert set(bt.universe_of(pre)) == {"QB1", "FBT", "RB0", "QBX"}
    assert set(bt.universe_week1(pre)) == {"QB1", "FBT", "RB0"}
    # the absent regular is valued from history (not zero games) on the real board
    board = pl.build_board(pre.players, _pool_history(), ruleset(), LEAGUE, {"volume": 1.0}, season=2025)
    qbx = next(v for v in board if v.player.key == "QBX")
    assert qbx.player.games > 0 and qbx.player.per_game["pass_attempts"] == pytest.approx(30.0)


def test_prepare_pool_on_a_live_set_only_flags():
    pre = _week1_set(retrospective=False)
    summary = pl.prepare_pool(pre, _pool_history())
    by = {p.key: p for p in pre.players}
    assert summary["added_absent"] == {} and not pre.added and not pre.widened
    assert by["FBT"].pos == "RB" and any("last charted as TE" in f for f in by["FBT"].flags)


def test_retrospective_only_after_kickoff(tmp_path, stubbed):
    so.save_snapshot(so.KIND_SLEEPER_PROJ, 2025, week_rows(), week=1, retrieved_at="2025-09-01T00:00:00Z",
                     root=tmp_path)
    pre, _ = pl.load_preseason(2025, root=tmp_path, ecr_path=tmp_path / "none.json", min_projected=1)
    assert pre.kickoff == "2025-09-04T00:00:00+00:00" and not pre.retrospective
