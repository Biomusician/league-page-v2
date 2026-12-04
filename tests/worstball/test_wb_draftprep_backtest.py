"""Draft-prep backtest: metrics (Spearman with ties, precision, tier
monotonicity, calibration), leakage guards, and a synthetic two-season fit.
Synthetic and offline; the board builder is a stand-in so these tests do not
depend on blend/value/tiers internals."""
from __future__ import annotations

import json
import math
import random

import pytest

from leaguepage.worstball import calibration as cb
from leaguepage.worstball import rules
from leaguepage.worstball.draftprep import backtest as bt
from leaguepage.worstball.draftprep.model import (SRC_SLEEPER_SEASON, SRC_SLEEPER_WEEK, ProjPlayer,
                                                  ValuedPlayer)

TEAMS = ("AAA", "BBB", "CCC", "DDD")
POS_SLOTS = (("QB", 2), ("RB", 4), ("WR", 4), ("TE", 2), ("K", 1))
WEEKS = 10


def ruleset():
    def rule(rid, stat, entity, coef, tier="CORE"):
        return {"id": rid, "stat": stat, "entity": entity, "coefficient": coef,
                "category": "opportunity_credit", "tier": tier}
    return rules.ruleset_from_dict({"ruleset_id": "synthetic", "version": "1", "rules": [
        rule("pts", "pass_attempts", "player", "1.00"),
        rule("dpts", "points_allowed", "dst", "1.00"),
        # outside CHARTED: must not count towards realised VALUE
        rule("junk", "rush_attempts", "player", "100.00", tier="EXPERIMENTAL"),
    ]})


def rec(season, week, pos, pid, pts, played=True, team="AAA"):
    q = {"dpts": pts} if pos == "DEF" else {"pts": pts, "junk": 1}
    return cb.Rec(season, week, pos, pid, pid.upper(), team, q, 0.0, 10, played, True)


def true_means(seasons, seed=3):
    """pid -> season -> true per-game mean. Means are reshuffled every season,
    so last season (history) says little and the projection knows the truth."""
    rng = random.Random(seed)
    pids = [(f"{t}-{p}{i}", p, t) for t in TEAMS for p, n in POS_SLOTS for i in range(n)]
    pids += [(t, "DEF", t) for t in TEAMS]
    return {pid: {"pos": pos, "team": team, **{s: rng.uniform(0, 20) for s in seasons}} for pid, pos, team in pids}


def population(means, seasons, seed=11):
    rng = random.Random(seed)
    out = []
    for s in seasons:
        for w in range(1, WEEKS + 1):
            for pid, m in means.items():
                out.append(rec(s, w, m["pos"], pid, m[s] + rng.gauss(0, 0.5), team=m["team"]))
    return out


def preseason(means, season):
    players = [ProjPlayer(key=pid, pos=m["pos"], name=pid, team=m["team"], games=17.0,
                          per_game={"pts_proj": m[season]}, sources={"pass_attempts": SRC_SLEEPER_WEEK},
                          adp=float(i))
               for i, (pid, m) in enumerate(sorted(means.items(), key=lambda kv: -kv[1][season]))]
    return bt.Preseason(season=season, week=1, players=players,
                        half_ppr={pid: -m[season] for pid, m in means.items()}, source="synthetic week 1",
                        last_modified=f"{season}-09-09T03:00:00+00:00", cutoff=f"{season}-09-15T23:59:59+00:00")


CALLS = []


def fake_build(players, history, ruleset, league, weights, ppg_sd=None, *, season):
    """value = weights['volume'] x projection + (1 - w) x last-season mean."""
    CALLS.append({"seasons": sorted({h.season for h in history}), "weights": dict(weights), "season": season,
                  "ppg_sd": dict(ppg_sd or {})})
    hist: dict = {}
    for h in history:
        hist.setdefault(h.pid, []).append(cb.fast_score(h, {"pts": 1.0, "dpts": 1.0}))
    w = weights["volume"]
    out = []
    for p in players:
        h = hist.get(p.key)
        past = sum(h) / len(h) if h else 0.0
        ppg = w * p.per_game.get("pts_proj", 0.0) + (1 - w) * past
        sd = (ppg_sd or {}).get(p.pos, 1.0)
        out.append(ValuedPlayer(player=p, ppg=ppg, ppg_sd=sd, total=ppg * p.games, replacement=0.0,
                                value=ppg, value_sd=sd))
    for pos in {v.player.pos for v in out}:
        mine = sorted((v for v in out if v.player.pos == pos), key=lambda v: -v.value)
        for i, v in enumerate(mine):
            v.pos_rank, v.pos_tier = i + 1, i // 2 + 1
    for i, v in enumerate(sorted(out, key=lambda v: -v.value)):
        v.rank, v.tier = i + 1, i // 6 + 1
    return out


# --- metrics ------------------------------------------------------------------------

def test_rank_avg_shares_tied_ranks():
    assert bt.rank_avg([3, 1, 2, 2]) == [4.0, 1.0, 2.5, 2.5]


def test_spearman_with_ties():
    assert bt.spearman([1, 2, 2, 3], [1, 2, 3, 4]) == pytest.approx(4.5 / math.sqrt(22.5))
    assert bt.spearman([1, 2, 3, 4], [40, 30, 20, 10]) == pytest.approx(-1.0)
    assert bt.spearman([1, 2, 3], [10, 100, 1000]) == pytest.approx(1.0)
    assert math.isnan(bt.spearman([1, 1, 1], [1, 2, 3]))
    assert math.isnan(bt.spearman([1, 2], [1, 2]))


def test_top_n_precision():
    pred = {"a": 5, "b": 4, "c": 3, "d": 2}
    real = {"a": 1, "b": 9, "c": 8, "e": 7}
    assert bt.top_n_precision(pred, real, 2) == 0.5          # predicted a,b; realised b,c
    assert bt.top_n_precision(pred, real, 3) == pytest.approx(2 / 3)


def test_tier_monotonicity_counts_violations():
    tiers = {"a": 1, "b": 1, "c": 2, "d": 3, "e": 3, "f": 0, "g": "below"}
    real = {"a": 10.0, "b": 8.0, "c": 9.5, "d": 1.0, "g": 50.0}   # e never appeared: 0
    res = bt.tier_monotonicity(tiers, real)
    assert res["means"] == {"1": 9.0, "2": 9.5, "3": 0.5}
    assert res["violations"] == [[1, 2]] and res["n_violations"] == 1 and res["pairs"] == 2
    ok = bt.tier_monotonicity({"a": 1, "b": 2, "c": 3}, {"a": 3.0, "b": 2.0, "c": 1.0})
    assert ok["n_violations"] == 0
    # equal means are a violation: the later tier is not worse
    assert bt.tier_monotonicity({"a": 1, "b": 2}, {"a": 1.0, "b": 1.0})["n_violations"] == 1


def test_ppg_calibration():
    res = bt.ppg_calibration([(10.0, 2.0, 11.0), (5.0, 1.0, 2.0), (8.0, 0.0, 8.0)])
    assert res["n"] == 3
    assert res["mean_error"] == pytest.approx((1 - 3 + 0) / 3, abs=1e-3)
    assert res["mae"] == pytest.approx(4 / 3, abs=1e-3)
    assert res["within_1sd"] == 0.5                          # sd 0 rows are not judged
    assert bt.ppg_calibration([])["n"] == 0


def test_evaluate_order_pools_unscored_and_unrealised():
    realised = {"a": {"pos": "QB", "value": 5.0}, "b": {"pos": "QB", "value": 3.0},
                "x": {"pos": "QB", "value": 9.0}}             # x: not on the board
    scores = {"a": ("QB", 3.0), "b": ("QB", 2.0), "z": ("QB", 1.0)}   # z never appeared
    res = bt.evaluate_order(scores, realised, {p: 10 for p in bt.POS_DEPTH})
    assert res["QB"]["n"] == 4
    # board x=0 (bottom), a=3, b=2, z=1 vs realised 9, 5, 3, 0
    assert res["QB"]["spearman"] == pytest.approx(bt.spearman([0, 3, 2, 1], [9, 5, 3, 0]), abs=1e-4)


# --- leakage ------------------------------------------------------------------------

def test_guard_history_rejects_target_or_later_seasons():
    hist = [rec(2024, 1, "QB", "q", 1.0), rec(2025, 3, "QB", "q", 1.0)]
    with pytest.raises(bt.LeakageError):
        bt.guard_history(hist, 2025)
    assert bt.guard_history(hist, 2026) == hist
    with pytest.raises(bt.LeakageError):
        bt.guard_history([{"season": 2027}], 2026)


def test_guard_preseason_only_week_one_weekly_rows():
    means = true_means([2025])
    good = preseason(means, 2025)
    assert bt.guard_preseason(good, 2025) is good
    for bad in (bt.Preseason(2025, None, good.players), bt.Preseason(2025, 2, good.players),
                bt.Preseason(2024, 1, good.players)):
        with pytest.raises(bt.LeakageError):
            bt.guard_preseason(bad, 2025)
    leaky = preseason(means, 2025)
    leaky.players[0].sources["games"] = SRC_SLEEPER_SEASON
    with pytest.raises(bt.LeakageError, match="season-row"):
        bt.guard_preseason(leaky, 2025)
    late = bt.Preseason(2025, 1, good.players, last_modified="2025-12-30", cutoff="2025-09-12")
    with pytest.raises(bt.LeakageError, match="cutoff"):
        bt.guard_preseason(late, 2025)


def test_backtest_season_never_feeds_realised_target_season_to_the_board():
    seasons = [2024, 2025]
    means = true_means(seasons)
    recs = population(means, seasons)
    hist = [r for r in recs if r.season < 2025]
    CALLS.clear()
    res = bt.backtest_season(2025, preseason(means, 2025), hist, recs, ruleset(), {}, bt.uniform_weights(0.5),
                             build_board=fake_build)
    assert CALLS and all(c["seasons"] == [2024] for c in CALLS)
    # the target season is handed to the builder, never inferred from the history
    assert all(c["season"] == 2025 for c in CALLS)
    # poisoning realised 2025 changes the grade but not the board
    poisoned = [r for r in recs if r.season < 2025] + [rec(r.season, r.week, r.pos, r.pid, -r.q.get("pts", r.q.get(
        "dpts")), team=r.team) for r in recs if r.season == 2025]
    CALLS.clear()
    res2 = bt.backtest_season(2025, preseason(means, 2025), hist, poisoned, ruleset(), {},
                              bt.uniform_weights(0.5), build_board=fake_build)
    assert all(c["seasons"] == [2024] for c in CALLS)
    assert res["n_board"] == res2["n_board"]
    assert res["board"]["overall"]["spearman"] > 0.3 > res2["board"]["overall"]["spearman"]
    with pytest.raises(bt.LeakageError):
        bt.backtest_season(2025, preseason(means, 2025), recs, recs, ruleset(), {}, bt.uniform_weights(0.5),
                           build_board=fake_build)


def test_charted_coefs_exclude_experimental_rules():
    assert bt.charted_coefs(ruleset()) == {"pts": 1.0, "dpts": 1.0}


# --- two-season fit -------------------------------------------------------------------

def test_two_season_fit_prefers_the_informative_projection(tmp_path):
    seasons = [2024, 2025, 2026]
    means = true_means(seasons)
    recs = population(means, seasons)

    def load_inputs(s):
        return preseason(means, s), [r for r in recs if r.season < s]

    fit = bt.fit_weights([2025, 2026], load_inputs, recs, ruleset(), {}, build_board=fake_build,
                         groups=("volume",), grid=(0.0, 0.5, 1.0))
    assert fit["weights"] == {"volume": 1.0}
    assert [x["held_out"] for x in fit["loso"]] == [2025, 2026]
    assert all(x["weights"] == {"volume": 1.0} for x in fit["loso"])
    assert fit["loso_mean_held_out"] > 0.9
    assert set(fit["ppg_sd"]) == {"QB", "RB", "WR", "TE", "K", "DEF"}
    assert all(0 < v < 2 for v in fit["ppg_sd"].values())   # noise sd 0.5 around the truth
    m = fit["metrics"]["2025"]
    # the stand-in values raw ppg, realised VALUE subtracts each position's
    # replacement, so the cross-position order is imperfect; within a position it is near-exact
    assert m["board"]["overall"]["spearman"] > 0.8
    assert m["board"]["mean_pos_spearman"] > 0.9
    base = m["baselines"]
    assert base["projection_only"]["overall"]["spearman"] > base["history_only"]["overall"]["spearman"]
    assert base["adp"]["mean_pos_spearman"] > 0.9            # adp follows the true order
    assert base["half_ppr"]["overall"]["spearman"] < 0        # half-PPR order is reversed here
    assert base["last_season_value"] is not None
    assert m["board"]["calibration"]["overall"]["n"] > 0
    assert m["board"]["calibration"]["overall"]["within_1sd"] > 0.5

    path = tmp_path / "weights.json"
    path.write_text(json.dumps({"comment": "keep me"}), encoding="utf-8")
    doc = bt.write_weights(path, fit)
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored == doc and stored["comment"] == "keep me"
    assert stored["groups"]["volume"] == 1.0 and stored["seasons"] == [2025, 2026]
    assert stored["fitted"] is True and "weights" not in stored and "ppg_sd" not in stored
    assert stored["note"] == bt.FITTED_NOTE
    assert stored["uncertainty"] == fit["ppg_sd"]
    assert stored["provenance"]["method"] == bt.METHOD
    # the written file is one the blend accepts
    from leaguepage.worstball.draftprep import blend
    loaded = blend.load_weights(path)
    assert blend.group_weights(loaded)["volume"] == 1.0
    assert stored["provenance"]["ruleset"]["fingerprint"] == ruleset().fingerprint


def test_fit_rejects_leaky_inputs():
    seasons = [2024, 2025]
    means = true_means(seasons)
    recs = population(means, seasons)
    with pytest.raises(bt.LeakageError):
        bt.fit_weights([2025], lambda s: (preseason(means, s), recs), recs, ruleset(), {},
                       build_board=fake_build, groups=("volume",), grid=(0.0, 1.0))
    with pytest.raises(bt.LeakageError):
        bt.fit_weights([2025], lambda s: (bt.Preseason(s, None, preseason(means, s).players), []), recs,
                       ruleset(), {}, build_board=fake_build, groups=("volume",), grid=(0.0, 1.0))


def test_single_season_fit_marks_sd_in_sample():
    seasons = [2024, 2025]
    means = true_means(seasons)
    recs = population(means, seasons)
    fit = bt.fit_weights([2025], lambda s: (preseason(means, s), [r for r in recs if r.season < s]), recs,
                         ruleset(), {}, build_board=fake_build, groups=("volume",), grid=(0.0, 1.0))
    assert fit["loso"] == [] and fit["loso_mean_held_out"] is None
    assert fit["ppg_sd_basis"].startswith("in-sample")
    assert fit["metrics"]["2025"]["basis"].startswith("IN-SAMPLE")


# --- review fixes -------------------------------------------------------------------------

def test_fit_grades_each_season_with_its_held_out_weights_and_sd():
    # Regression: per-season metrics were graded with the final weights and an SD
    # pooled from every season, both fitted on the season being graded.
    seasons = [2024, 2025, 2026]
    means = true_means([2023] + seasons)
    recs = population(means, [2023] + seasons)
    # 2026's realised scores sit 5 points above every projection: its residuals,
    # and only its, are large
    recs = [rec(r.season, r.week, r.pos, r.pid, r.q.get("pts", r.q.get("dpts")) + (5.0 if r.season == 2026 else 0.0),
                team=r.team) for r in recs]

    def load_inputs(s):
        return preseason(means, s), [r for r in recs if r.season < s]

    fit = bt.fit_weights(seasons, load_inputs, recs, ruleset(), {}, build_board=fake_build,
                         groups=("volume",), grid=(0.0, 1.0))
    picks = {x["held_out"]: x["weights"] for x in fit["loso"]}
    for s in seasons:
        m = fit["metrics"][str(s)]
        assert m["weights"] == picks[s] and m["basis"].startswith("held out")
        assert fit["metrics_in_sample"][str(s)]["basis"].startswith("IN-SAMPLE")
        assert fit["metrics_in_sample"][str(s)]["weights"] == fit["weights"]
    # 2026's own residuals inflate the pooled SD but never the SD it is graded with
    assert fit["ppg_sd"]["WR"] > 2.0
    assert fit["metrics"]["2026"]["ppg_sd"]["WR"] < 1.0
    assert fit["metrics"]["2025"]["ppg_sd"]["WR"] > 2.0


def test_backtest_reports_both_pools_weeks_2plus_and_tier_sensitivity():
    seasons = [2024, 2025]
    means = true_means(seasons)
    recs = population(means, seasons)
    pre = preseason(means, 2025)
    # a regular the week-1 set left out, added by the pool
    pre.players.append(ProjPlayer(key="AAA-QB0x", pos="QB", name="x", team="AAA", games=0.0))
    pre.added.add("AAA-QB0x")
    res = bt.backtest_season(2025, pre, [r for r in recs if r.season < 2025], recs, ruleset(), {},
                             bt.uniform_weights(1.0), build_board=fake_build)
    assert res["n_universe"] == res["n_universe_week1"] + 1 and res["n_added_absent"] == 1
    assert res["board"]["QB"]["n_common"] == res["board"]["QB"]["n_common_w1"] + 1
    assert "mean_pos_spearman_common_w1" in res["board"]
    assert res["weeks_2plus"]["board"]["mean_pos_spearman_common"] > 0.9
    assert set(res["tier_sensitivity"]) == {str(x) for x in bt.TIER_SEP_GRID}
    assert res["projection_timing"]["post_kickoff"] is False


def test_realised_values_can_drop_week_one():
    recs = [rec(2025, 1, "WR", "a", 100.0), rec(2025, 2, "WR", "a", 1.0), rec(2025, 1, "WR", "b", 1.0),
            rec(2025, 2, "WR", "b", 5.0)] + [rec(2025, w, "DEF", "AAA", 1.0) for w in (1, 2)]
    full = bt.realised_values(recs, {"pts": 1.0, "dpts": 1.0}, 2025)
    later = bt.realised_values(recs, {"pts": 1.0, "dpts": 1.0}, 2025, from_week=2)
    assert full["a"]["ppa"] > full["b"]["ppa"] and later["a"]["ppa"] < later["b"]["ppa"]
