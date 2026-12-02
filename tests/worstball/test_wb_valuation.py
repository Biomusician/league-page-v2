"""VALUE and wb-forecast-0.1: no leakage, shrinkage, scheduled weeks, and a board that keeps
observed and forecast apart and escapes every name."""
from __future__ import annotations

import html
import importlib.util
import random
import re
from pathlib import Path

import pytest

from leaguepage.worstball import calibration as cb
from leaguepage.worstball import forecast as fc
from leaguepage.worstball import rules
from leaguepage.worstball import valuation as vl

COEFS = {"pts": 1.0}
TEAMS = ("AAA", "BBB", "CCC", "DDD")
POS_SLOTS = (("QB", 1), ("RB", 2), ("WR", 2), ("TE", 1), ("K", 1))


def rec(season, week, pos, pid, pts, played=True, team="AAA", name=None, q=None):
    return cb.Rec(season, week, pos, pid, name or pid.upper(), team, q if q is not None else {"pts": pts},
                  0.0, 10, played, True)


def league(seasons=(2024, 2025, 2026), weeks=10, seed=7):
    """Four teams; DDD has a bye in week 5. Every player misses some games."""
    rng = random.Random(seed)
    recs, status = [], {}
    for s in seasons:
        for w in range(1, weeks + 1):
            for t in TEAMS:
                if t == "DDD" and w == 5:
                    continue
                recs.append(rec(s, w, "DEF", t, rng.uniform(-2, 8), team=t))
                for pos, n in POS_SLOTS:
                    for i in range(n):
                        pid = f"{t}-{pos}{i}"
                        played = rng.random() > 0.2
                        recs.append(rec(s, w, pos, pid, rng.gauss(1.0, 5.0), played=played, team=t))
                        status[(s, w, pid)] = ("ACT" if played else rng.choice(("INA", "RES")), t)
    return recs, status


# --- leakage ---------------------------------------------------------------------

def test_forecast_reads_nothing_at_or_after_the_target_week():
    recs, status = league()
    base = vl.forecast_week_v01(recs, COEFS, 2026, 8, status=status, teams_playing=set(TEAMS))
    assert base and all(r["evidence"]["method"] == vl.METHOD for r in base)
    future = [r for r in recs if r.season == 2026 and r.week >= 8]
    poisoned = [r for r in recs if not (r.season == 2026 and r.week >= 8)]
    poisoned += [rec(r.season, r.week, r.pos, r.pid, 999.0, played=not r.played, team=r.team) for r in future]
    poisoned += [rec(2026, 11, "QB", "AAA-QB0", -999.0), rec(2027, 1, "QB", "AAA-QB0", 999.0)]
    later_status = dict(status)
    for (s, w, pid) in status:
        if s == 2026 and w >= 8:
            later_status[(s, w, pid)] = ("RES", "ZZZ")
    later_status[(2027, 1, "AAA-QB0")] = ("RES", "ZZZ")
    assert vl.forecast_week_v01(poisoned, COEFS, 2026, 8, status=later_status, teams_playing=set(TEAMS)) == base


def test_the_leakage_test_is_not_vacuous():
    """The week before the target, and last week's roster status, DO move the forecast."""
    recs, status = league()
    base = {r["gsis_id"]: r for r in vl.forecast_week_v01(recs, COEFS, 2026, 8, status=status)}
    changed = [rec(r.season, r.week, r.pos, r.pid, 50.0, team=r.team) if (r.season, r.week, r.pid) ==
               (2026, 7, "AAA-QB0") else r for r in recs]
    moved = {r["gsis_id"]: r for r in vl.forecast_week_v01(changed, COEFS, 2026, 8, status=status)}
    assert moved["AAA-QB0"]["expected_if_plays"] > base["AAA-QB0"]["expected_if_plays"]
    st = dict(status)
    st[(2026, 7, "AAA-QB0")] = ("RES", "AAA")
    moved = {r["gsis_id"]: r for r in vl.forecast_week_v01(recs, COEFS, 2026, 8, status=st)}
    assert moved["AAA-QB0"]["p_available"] != base["AAA-QB0"]["p_available"]


def test_availability_and_intervals_are_fit_only_on_earlier_seasons():
    recs, status = league()
    base = vl.forecast_week_v01(recs, COEFS, 2026, 8, status=status)
    assert all(r["evidence"]["availability_fit"].startswith("2024-2025") for r in base)
    # rewriting the target season's earlier weeks' OUTCOMES leaves the fitted table alone:
    # only the player's own history moves, never the availability cell rates
    flipped = [rec(r.season, r.week, r.pos, r.pid, 0.0, played=not r.played or r.pos == "DEF", team=r.team)
               if r.season == 2026 and r.week < 7 else r for r in recs]
    other = vl.forecast_week_v01(flipped, COEFS, 2026, 8, status=status)
    cells = {tuple(r["evidence"]["availability_cell"]): (r["p_available"], r["evidence"]["availability_cell_n"])
             for r in base if r["position"] != "DEF"}
    for r in other:
        if r["position"] != "DEF" and tuple(r["evidence"]["availability_cell"]) in cells:
            assert cells[tuple(r["evidence"]["availability_cell"])] == (r["p_available"],
                                                                        r["evidence"]["availability_cell_n"])
    for r in base:
        assert r["low80"] <= r["expected_if_plays"] <= r["high80"]


def test_rows_match_record_batch_and_bye_teams_are_skipped():
    recs, status = league()
    rows = vl.forecast_week_v01(recs, COEFS, 2026, 8, status=status, teams_playing={"AAA", "BBB", "CCC"})
    keys = {"gsis_id", "name", "position", "team", "p_available", "expected_if_plays", "expected_per_week",
            "low80", "high80", "evidence"}
    assert all(set(r) == keys for r in rows)
    assert not any(r["team"] == "DDD" for r in rows)
    assert all(r["p_available"] == 1.0 for r in rows if r["position"] == "DEF")
    with pytest.raises(fc.ForecastError):
        vl.forecast_week_v01(recs, COEFS, 2027, 1)


# --- VALUE ------------------------------------------------------------------------

def qb_league():
    """15 steady QBs near zero, one regular at +4 every week, one star with two +15 games."""
    recs = []
    for w in range(1, 13):
        for i in range(17):
            recs.append(rec(2026, w, "DEF", f"T{i}", 0.0, team=f"T{i}"))
        for i in range(15):
            recs.append(rec(2026, w, "QB", f"filler{i}", (i - 7) / 7, team=f"T{i}"))
        recs.append(rec(2026, w, "QB", "regular", 4.0, team="T15"))
        recs.append(rec(2026, w, "QB", "star", 15.0, played=w in (11, 12), team="T16"))
    return recs


def test_a_two_appearance_star_does_not_outrank_a_full_season_regular():
    v = vl.season_value(qb_league(), COEFS, 2026, 12)
    by = {r["pid"]: r for r in v["rows"]}
    star, regular = by["star"], by["regular"]
    assert star["ppa"] > regular["ppa"]                       # raw, he looks like the best QB
    assert star["shrunk"] < star["ppa"] and star["reliability"] < regular["reliability"]
    assert star["value"] < regular["value"] and star["rank"] > regular["rank"]


def test_value_counts_scheduled_weeks_from_week_one():
    recs = []
    for w in range(1, 11):
        for t in ("AAA", "BBB"):
            if t == "BBB" and w == 4:
                continue                                       # BBB bye
            recs.append(rec(2026, w, "DEF", t, 1.0, team=t))
        if w >= 6:                                             # late call-up: no line at all before week 6
            recs.append(rec(2026, w, "RB", "callup", 3.0, team="AAA"))
        if w != 4:
            recs.append(rec(2026, w, "RB", "byeguy", 3.0, team="BBB"))
    prior = {p: {"k": 1.0, "mu": 0.0} for p in vl.POSITIONS}
    v = vl.season_value(recs, COEFS, 2026, 10, prior)
    by = {r["pid"]: r for r in v["rows"]}
    assert (by["callup"]["apps"], by["callup"]["scheduled"]) == (5, 10)
    assert by["callup"]["availability"] == 0.5
    assert by["callup"]["value"] == pytest.approx(0.5 * (by["callup"]["shrunk"] - v["replacement"]["RB"]))
    assert (by["byeguy"]["apps"], by["byeguy"]["scheduled"]) == (9, 9)     # his bye is not a miss
    assert by["BBB"]["scheduled"] == 9 and by["AAA"]["scheduled"] == 10


def test_tiers_and_ranks_within_position():
    v = vl.season_value(qb_league(), COEFS, 2026, 12)
    vl.assign_tiers(v["rows"])
    qbs = sorted((r for r in v["rows"] if r["pos"] == "QB"), key=lambda r: r["pos_rank"])
    assert qbs[0]["pid"] == "regular" and qbs[0]["tier"] == 1
    tiers = [r["tier"] for r in qbs if r["tier"] != "below"]
    assert tiers == sorted(tiers)


def test_fit_prior_recovers_more_shrinkage_for_noisier_positions():
    rng = random.Random(3)
    recs = []
    for s in (2023, 2024):
        for i in range(30):
            true_qb, true_te = rng.gauss(0, 3), rng.gauss(0, 0.3)
            for w in range(1, 15):
                recs.append(rec(s, w, "QB", f"qb{i}", true_qb + rng.gauss(0, 6), team=f"T{i}"))
                recs.append(rec(s, w, "TE", f"te{i}", true_te + rng.gauss(0, 4), team=f"T{i}"))
    k = vl.fit_prior(recs, COEFS, [2023, 2024])
    assert k["TE"]["k"] > 5 * k["QB"]["k"]


# --- the board --------------------------------------------------------------------

def _board_module():
    path = Path(__file__).resolve().parents[2] / "scripts" / "draft_board_worstball.py"
    spec = importlib.util.spec_from_file_location("draft_board_worstball", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_board_escapes_names_and_keeps_observed_and_forecast_apart():
    board = _board_module()
    rs = rules.load_ruleset("candidates/balanced_v0.4_candidate")
    evil = '<script>alert("x")</script> & Sons'
    recs = []
    for w in range(1, 7):
        for t in ("AAA", "BBB"):
            recs.append(rec(2026, w, "DEF", f"{t}", 0, team=t, name=f"{t} D/ST",
                            q={"dst_points_allowed": 20, "dst_baseline": 1}))
        recs.append(rec(2026, w, "RB", "evil", 0, team="AAA", name=evil,
                        q={"rush_attempt": 10, "rush_yard": 30, "fumble": 1}))
        recs.append(rec(2026, w, "RB", "plain", 0, team="BBB", name="Plain Back",
                        q={"rush_attempt": 12, "rush_yard": 60, "rush_td": 1}))
    out = board.build_board(recs, rs, 2026, 6, status=None, playing={"AAA"})
    page = out["page"]
    assert evil not in page and html.escape(evil) in page
    assert "Private research; forecasts are experimental, not league facts" in page
    assert "Observed" in page and "Forecast (experimental)" in page and "ADP" not in page
    body = page.split("<tbody>")[1].split("</tbody>")[0]
    rows = re.findall(r"<tr data-pos=.*?</tr>", body)
    assert len(rows) == len(out["rows"]) == 4
    for row in rows:
        groups = [c.split()[0] for c in re.findall(r'<td class="([^"]*)"', row)]
        assert groups == ["pl"] * 4 + ["obs"] * 6 + ["val"] * 6 + ["fc"] * 4
    plain = next(r for r in rows if "Plain Back" in r)
    assert "bye in week 7" in plain                            # BBB has no week-7 game
    evil_row = next(r for r in rows if "Sons" in r)
    assert "bye in week" not in evil_row and "not forecast" not in evil_row
