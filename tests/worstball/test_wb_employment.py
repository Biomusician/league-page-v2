"""Employment Premium v2 and the Unemployment Line (employment.py). Synthetic only.

The rule under test (Specialist E, R3g): ROLE REDUCTION needs two consecutive
non-neutral active games with snap share AND opportunity share under 0.70 x
the player's baseline. Byes, absences, one odd game, blowouts and missing snap
rows must never produce it; a sustained two-game drop must.
"""
from __future__ import annotations

import pytest

from leaguepage.worstball import calibration as cb
from leaguepage.worstball import employment as em

BANNED = ("bench", "demot", "injur")


def pw(week, *, season=2026, pid="p1", name="Pat Runner", pos="RB", team="AAA", state=em.PLAYED, status="ACT",
       snap=0.80, opp=10, team_opp=25, margin=3, in_pool=True, team_game=True, mates=None, **kw):
    if state == em.BYE:
        team_game = False
    return em.PlayerWeek(season=season, week=week, pid=pid, name=name, pos=pos, team=team, state=state,
                         status=status, team_game=team_game, margin=margin if team_game else None,
                         snap_pct=snap if state in (em.PLAYED, em.ACTIVE_NO_OPP) else kw.pop("snap_pct", None),
                         opp=opp if state == em.PLAYED else 0, team_opp=team_opp, in_pool=in_pool and
                         state == em.PLAYED, teammates_share=mates if mates is not None else {"Backup Back": 0.20},
                         **kw)


def normal(weeks, **kw):
    return [pw(w, **kw) for w in weeks]


def low(week, **kw):
    """A game well under 0.70 x baseline on both snaps (0.80) and carry share (10/25)."""
    kw.setdefault("mates", {"Backup Back": 0.55})
    kw.setdefault("snap", 0.30)
    return pw(week, opp=3, **kw)


def label(history, pos="RB", **kw):
    f = em.unemployment_label(history, pos, **kw)
    return None if f is None else f.label


# --- Unemployment Line ------------------------------------------------------------------

def test_sustained_two_game_drop_is_role_reduction_with_evidence_and_a_neutral_explanation():
    h = normal(range(1, 7)) + [low(7), low(8)]
    f = em.unemployment_label(h, "RB")
    assert f.label == em.LBL_ROLE and f.weeks_in_state == 2 and f.week == 8
    assert f.evidence["base_snap"] == pytest.approx(0.80) and f.evidence["base_share"] == pytest.approx(0.40)
    assert f.evidence["recent_snap"] == [0.30, 0.30] and f.evidence["weeks"] == [7, 8]
    assert f.evidence["gainer"][0] == "Backup Back"          # context only
    assert f.evidence["gainer"][1] == pytest.approx(0.20) and f.evidence["gainer"][2] == pytest.approx(0.55)
    assert "80% -> 30%, 30%" in f.explanation and "carry share 40% -> 12%, 12%" in f.explanation
    assert "wks 7-8" in f.explanation and "Cause not in the data" in f.explanation
    assert not any(b in f.explanation.lower() for b in BANNED)


def test_one_odd_game_is_not_role_reduction():
    assert label(normal(range(1, 7)) + [low(7)]) is None
    assert label(normal(range(1, 7)) + [low(7), pw(8)]) is None
    # an odd game, a normal game, an odd game: the normal game breaks the run
    assert label(normal(range(1, 7)) + [low(7), pw(8), low(9)]) is None


def test_bye_week_is_labelled_bye_and_does_not_break_or_start_a_run():
    h = normal(range(1, 7)) + [pw(7, state=em.BYE, status="ACT")]
    f = em.unemployment_label(h, "RB")
    assert f.label == em.LBL_BYE
    assert label(normal(range(1, 7)) + [low(7), pw(8, state=em.BYE)]) == em.LBL_BYE
    assert label(normal(range(1, 7)) + [pw(7, state=em.BYE), pw(8)]) is None
    # a bye between two low games: the low games are still consecutive team games
    assert label(normal(range(1, 7)) + [low(7), pw(8, state=em.BYE), low(9)]) == em.LBL_ROLE


def test_injury_adjacent_games_are_neutral_and_inactive_is_shown_as_weeks():
    h = normal(range(1, 7)) + [low(7), pw(8, state=em.INACTIVE, status="INA", status_abbr="A01")]
    f = em.unemployment_label(h, "RB")
    assert f.label == em.LBL_INACTIVE and f.weeks_in_state == 1
    assert "INACTIVE 1 week" in f.explanation and "not a role finding" in f.explanation
    assert not any(b in f.explanation.lower() for b in BANNED)
    # back from the inactive week with a low game, then low again: week 7 (game before the INA week)
    # and week 9 (first game back) are neutral, so only week 10 counts -- no role reduction yet
    h2 = h + [low(9), low(10)]
    assert label(h2) is None
    # a further low game makes it two non-neutral games in a row
    assert label(h2 + [low(11)]) == em.LBL_ROLE
    # several inactive weeks count up, never become unemployment
    h3 = h + [pw(9, state=em.INACTIVE, status="INA"), pw(10, state=em.BYE), pw(11, state=em.INACTIVE, status="INA")]
    f3 = em.unemployment_label(h3, "RB")
    assert f3.label == em.LBL_INACTIVE and f3.weeks_in_state == 3


def test_reserve_list_resets_a_run_and_shows_the_raw_code():
    h = normal(range(1, 7)) + [low(7), pw(8, state=em.RESERVE, status="RES", status_abbr="R48")]
    f = em.unemployment_label(h, "RB")
    assert f.label == em.LBL_RESERVE and "code R48" in f.explanation
    assert label(h + [pw(9), low(10)]) is None


def test_missing_snap_rows_read_as_unknown_not_zero():
    # active games whose snap row is missing (ambiguous PFR id, late file) are skipped, never 0%
    no_row = dict(snap=None)
    h = normal(range(1, 7)) + [pw(7, opp=3, **no_row), pw(8, opp=3, **no_row)]
    assert label(h) is None
    # one low game with a row, one without: still only one counted game
    assert label(normal(range(1, 7)) + [low(7), pw(8, opp=3, **no_row)]) is None
    # status ACT with no snap row in a published game is ACTIVE NO SNAPS, a separate label
    f = em.unemployment_label(normal(range(1, 7)) + [pw(7, state=em.ACTIVE_DNP, mates={"Other Back": 0.9})], "RB")
    assert f.label == em.LBL_NO_SNAPS and "Other Back had 90% of his team's carries" in f.explanation
    # no participation evidence at all
    assert label(normal(range(1, 7)) + [pw(7, state=em.UNKNOWN, status=None)]) == em.LBL_UNKNOWN


def test_blowouts_are_neutral():
    assert label(normal(range(1, 7)) + [low(7, margin=-28), low(8)]) is None
    assert label(normal(range(1, 7)) + [low(7, margin=24), low(8), low(9)]) == em.LBL_ROLE


def test_only_material_players_can_be_flagged():
    part_timer = normal(range(1, 7), snap=0.40)
    assert label(part_timer + [low(7, snap=0.10), low(8, snap=0.10)]) is None
    # too few baseline games
    assert label(normal(range(1, 3)) + [low(3), low(4)]) is None
    # outside the usage pool
    assert label(normal(range(1, 7), in_pool=False) + [low(7), low(8)]) is None
    # material_only=False still reports a status for a rostered non-starter
    f = em.unemployment_label(part_timer + [pw(7, state=em.RESERVE, status="RES")], "RB", material_only=False)
    assert f.label == em.LBL_RESERVE and f.evidence["material"] is False
    assert em.unemployment_label(part_timer + [pw(7, state=em.RESERVE, status="RES")], "RB") is None


def test_snaps_alone_or_share_alone_is_not_enough():
    snaps_only = [pw(7, snap=0.30), pw(8, snap=0.30)]          # share unchanged
    share_only = [pw(7, opp=3), pw(8, opp=3)]                   # snaps unchanged
    assert label(normal(range(1, 7)) + snaps_only) is None
    assert label(normal(range(1, 7)) + share_only) is None


def test_qb_lost_start_needs_three_verified_starts_and_two_straight_games():
    qb = dict(pos="QB", name="Quinn Back", snap=0.95, opp=35, team_opp=36)
    starts = [pw(w, verified_start=True, **qb) for w in range(1, 5)]
    # he still plays (a few snaps), so the status labels do not apply; another QB is verified both weeks
    lost = [pw(w, verified_start=False, mates={"New Starter": 0.8}, **{**qb, "snap": 0.9, "opp": 30})
            for w in (5, 6)]
    f = em.unemployment_label(starts + lost, "QB")
    assert f.label == em.LBL_ROLE and f.evidence["rule"] == "QB lost start" and f.evidence["weeks"] == [5, 6]
    assert "New Starter" in f.explanation and not any(b in f.explanation.lower() for b in BANNED)
    assert label(starts + lost[:1], pos="QB") is None
    # sources disagree (verified_start None): not evidence
    unsure = [pw(w, verified_start=None, **qb) for w in (5, 6)]
    assert label(starts + unsure, pos="QB") is None
    assert label(starts[:2] + lost, pos="QB") is None


# --- the table builder ----------------------------------------------------------------

def _sources(**over):
    games = {(w, "AAA"): {"game_id": f"g{w}", "final": True, "margin": 3, "qb_id": "qb1"} for w in range(1, 7)}
    games.update({(w, "BBB"): {"game_id": f"g{w}", "final": True, "margin": -3, "qb_id": None} for w in range(1, 7)})
    pbp = {(w, "AAA"): {"first_dropback": "qb1", "dropbacks": {"qb1": 30}, "carries": {"r1": 10, "r2": 5},
                        "targets": {}, "kicks": {}} for w in range(1, 7)}
    base = dict(season=2026, games=games, snaps={(w, "r1"): (0.8, 50, 0) for w in (1, 2, 3)},
                snap_teams={(w, "AAA") for w in range(1, 7)}, snap_linked={"r1", "r2"},
                roster={(1, "r1"): ("ACT", "AAA", "A01"), (2, "r1"): ("ACT", "AAA", "A01"),
                        (3, "r1"): ("ACT", "AAA", "A01"), (4, "r1"): ("CUT", "AAA", "W03")},
                pbp=pbp, names={"r1": "Run One", "r2": "Run Two"}, positions={"r1": "RB", "r2": "RB"},
                last_final_week=6)
    base.update(over)
    return em.SeasonSources(**base)


def _recs(weeks=(1, 2, 3)):
    return [cb.Rec(2026, w, "RB", "r1", "Run One", "AAA", {"pts": 5.0}, 0.0, 10, True, True) for w in weeks]


SCORE = lambda r: r.q["pts"]   # noqa: E731


def test_cut_status_and_no_row_after_it_read_off_roster():
    rows = em.build_table(_sources(), _recs(), SCORE, 6)
    by = {x.week: x for x in rows}
    assert [by[w].state for w in (1, 2, 3)] == [em.PLAYED] * 3
    assert by[4].state == em.OFF_ROSTER and by[4].status == "CUT" and by[4].status_abbr == "W03"
    assert by[5].state == em.OFF_ROSTER and by[5].status_inferred and by[5].status_abbr is None
    assert by[1].share == pytest.approx(10 / 15) and by[1].teammates_share == {"Run Two": pytest.approx(5 / 15)}
    assert not by[5].rostered
    f = em.unemployment_label(rows[:5], "RB", material_only=False)
    assert f.label == em.LBL_OFF and f.weeks_in_state == 2 and "no roster row since status CUT" in f.explanation
    f4 = em.unemployment_label(rows[:4], "RB", material_only=False)
    assert f4.label == em.LBL_OFF and "status CUT, code W03" in f4.explanation


def test_missing_or_ambiguous_snap_rows_are_unknown_never_zero_snaps():
    roster = {(w, "r1"): ("ACT", "AAA", "A01") for w in range(1, 7)}
    snaps = {(w, "r1"): (0.8, 50, 0) for w in (1, 2, 3)}
    snaps[(5, "r1")] = None                                    # two rows for one player-week
    src = _sources(roster=roster, snaps=snaps, snap_teams={(w, "AAA") for w in range(1, 6)})
    by = {x.week: x for x in em.build_table(src, _recs(), SCORE, 6)}
    assert by[4].state == em.ACTIVE_DNP and by[4].snap_pct is None   # linked, published, no row: no snaps
    assert by[5].state == em.UNKNOWN and by[5].snap_pct is None      # ambiguous row
    assert by[6].state == em.UNKNOWN                                 # snap counts not published yet
    unlinked = _sources(roster=roster, snap_linked=set())
    assert {x.week: x for x in em.build_table(unlinked, _recs(), SCORE, 6)}[4].state == em.UNKNOWN


def test_qb_verified_start_needs_first_dropback_and_schedule_to_agree():
    recs = [cb.Rec(2026, w, "QB", q, q, "AAA", {"pts": 1.0}, 0.0, 30, True, True) for w in (1, 2) for q in ("qb1",
                                                                                                         "qb2")]
    pbp = {(1, "AAA"): {"first_dropback": "qb1", "dropbacks": {"qb1": 30, "qb2": 1}, "carries": {}, "targets": {},
                        "kicks": {}},
           (2, "AAA"): {"first_dropback": "qb2", "dropbacks": {"qb2": 30}, "carries": {}, "targets": {},
                        "kicks": {}}}
    src = _sources(pbp=pbp, positions={"qb1": "QB", "qb2": "QB"}, names={"qb1": "Q One", "qb2": "Q Two"})
    by = {(x.pid, x.week): x for x in em.build_table(src, recs, SCORE, 2)}
    assert by[("qb1", 1)].verified_start is True and by[("qb2", 1)].verified_start is False
    assert by[("qb1", 2)].verified_start is None          # schedule says qb1, first dropback qb2: unverified


# --- Employment Premium v2 --------------------------------------------------------------

def _season_rows(season, n_players=30, weeks=10, absent_from=None, score=6.0):
    rows = []
    for i in range(n_players):
        for w in range(1, weeks + 1):
            gone = absent_from is not None and i % 2 == 0 and w >= absent_from
            rows.append(em.PlayerWeek(season=season, week=w, pid=f"s{season}p{i}", name=f"P{i}", pos="RB",
                                      team="AAA", state=em.RESERVE if gone else em.PLAYED,
                                      status="RES" if gone else "ACT", snap_pct=None if gone else 0.7,
                                      in_pool=not gone, score=None if gone else score, backup=2.0))
    return rows


def test_forward_table_is_fitted_only_on_seasons_before_the_one_it_is_applied_to():
    prior = _season_rows(2024, absent_from=6) + _season_rows(2025)
    cur = _season_rows(2026, weeks=8)
    t = em.fit_forward_table(prior + cur, 2026)
    assert t.fitted_on == (2024, 2025)
    # changing this season (or any later one) cannot change the table
    changed = _season_rows(2026, weeks=8, absent_from=2, score=50.0) + _season_rows(2027, absent_from=1)
    t2 = em.fit_forward_table(prior + changed, 2026)
    assert (t2.by_state, t2.full, t2.by_pos, t2.pos_mean_epg, t2.examples) == \
           (t.by_state, t.full, t.by_pos, t.pos_mean_epg, t.examples)
    # changing a prior season does
    t3 = em.fit_forward_table(_season_rows(2024) + _season_rows(2025), 2026)
    assert t3.by_state != t.by_state
    # a reserve-list state forecasts fewer games than a playing state
    assert t.by_state["RESERVE"][0] / t.by_state["RESERVE"][1] < t.by_state["PLAYED"][0] / t.by_state["PLAYED"][1]
    # and a table that has seen the season cannot be applied to it
    with pytest.raises(ValueError):
        em.employment_premium_v2(cur, em.fit_forward_table(prior + cur, 2027), 8)


def test_epv_keeps_observed_evidence_and_forward_probability_apart():
    prior = _season_rows(2024, absent_from=6) + _season_rows(2025, absent_from=7)
    t = em.fit_forward_table(prior, 2026, min_cell=1)
    cur = _season_rows(2026, n_players=2, weeks=8, absent_from=7)     # player 0 on reserve weeks 7-8
    out = {x["pid"]: x for x in em.employment_premium_v2(cur, t, 8)}
    gone, ok = out["s2026p0"], out["s2026p1"]
    assert set(gone["observed"]) & set(gone["forward"]) == set()     # no field appears in both
    assert "p_fwd" not in gone["observed"] and "availability" not in gone["forward"]
    assert gone["observed"]["games"] == 6 and gone["observed"]["scheduled"] == 8
    assert gone["observed"]["availability"] == pytest.approx(0.75)
    assert gone["observed"]["reserve"] == 2 and gone["observed"]["epg"] == pytest.approx(4.0)
    f = gone["forward"]
    assert f["state"] == "RESERVE" and f["run"] == 2 and f["fitted_on"] == (2024, 2025)
    pm = t.pos_mean_epg["RB"]
    assert f["rate_shrunk"] == pytest.approx((6 * 4.0 + em.SHRINK_K * pm) / (6 + em.SHRINK_K))
    assert f["epv_fwd"] == pytest.approx(f["p_fwd"] * f["rate_shrunk"])
    # the forward probability is not the observed availability
    assert f["p_fwd"] != pytest.approx(gone["observed"]["availability"])
    assert ok["forward"]["p_fwd"] > f["p_fwd"] and ok["forward"]["epv_fwd"] > f["epv_fwd"]


def test_thin_cells_fall_back_and_no_history_uses_the_default():
    empty = em.fit_forward_table([], 2026)
    assert empty.fitted_on == () and em.p_forward(empty, "RB", "PLAYED", 3, 1.0) == (em.DEFAULT_P,
                                                                                    "default (no prior seasons)")
    t = em.fit_forward_table(_season_rows(2025, n_players=2), 2026)      # 2 players: every cell under 40
    assert em.p_forward(t, "RB", "PLAYED", 5, 1.0)[1] == "default (no prior seasons)"


def test_week_findings_lists_established_players_and_always_includes_rostered_ones():
    star = normal(range(1, 7), pid="star", name="Star Back") + [low(7, pid="star", name="Star Back"),
                                                                 low(8, pid="star", name="Star Back")]
    depth = normal(range(1, 8), pid="depth", name="Depth Back", snap=0.3) + [
        pw(8, pid="depth", name="Depth Back", state=em.INACTIVE, status="INA")]
    fine = normal(range(1, 9), pid="fine", name="Fine Back")
    rows = star + depth + fine
    got = {f["pid"]: f["finding"].label for f in em.week_findings(rows, 8)}
    assert got == {"star": em.LBL_ROLE}
    got2 = {f["pid"]: f["finding"].label for f in em.week_findings(rows, 8, always={"depth"})}
    assert got2 == {"star": em.LBL_ROLE, "depth": em.LBL_INACTIVE}
