"""Settlement states, official result locks, rulings, corrections after the lock, playoffs."""
from __future__ import annotations

from decimal import Decimal

import pytest

from leaguepage.worstball import competition as comp
from leaguepage.worstball import db, eligibility as el, rules, settlement as stl
from leaguepage.worstball import stats as st
from leaguepage.worstball import weekly as wk

RS = rules.load_ruleset("balanced_v0.2")
D = Decimal
PLAYED = el.Participation(el.PLAYED, "fixture", 30)
VAC = {"policy": "C", "margin": "2.00", "fallback": "-15.00"}
POOL = {"RB": (D("-20"), "x")}
CID = "settle"
CONFIG = {"competition_id": CID, "regular_season_weeks": [1, 2], "median_game": False,
          "playoffs": {"teams": 4, "weeks": [3, 4], "reseed": False}}


def team(carries: int, yards: int = 0):
    line = st.make_line(st.PLAYER, "00-X", dict(rush_attempts=carries, rush_yards=yards), game_id="g")
    return {"p": wk.PlayerWeek("p", "Runner", ("RB",), "T", line, PLAYED)}


def week_result(week, carries: dict, pairs):
    rosters = {rid: team(c) for rid, c in carries.items()}
    return wk.compute_week(week, rosters, pairs, RS, "CORE", ("RB",), {"RB": ("RB",)}, VAC, POOL)


def record(con, week, carries, pairs, status=wk.FINAL):
    return comp.record_week(con, CID, week_result(week, carries, pairs), status=status, reasons=[],
                            source_revisions={}, names={r: f"T{r}" for r in carries})[0]


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "wb.sqlite3")
    stl.ensure_schema(c)
    return c


def test_three_separate_states(con):
    record(con, 1, {1: 10, 2: 9}, [(1, 2)], status=wk.DATA_COMPLETE)
    s = stl.week_state(con, CID, 1)
    assert (s["data_complete"], s["settled"], s["official_locked"]) == (True, False, False)
    assert stl.settle_week(con, CID, 1)["action"].startswith("not settled")
    record(con, 1, {1: 10, 2: 9}, [(1, 2)], status=wk.FINAL)
    out = stl.settle_week(con, CID, 1)
    assert out["action"] == "locked" and out["official_locked"]
    assert stl.settle_week(con, CID, 1)["action"] == "already locked"


def test_correction_after_lock_changes_analysis_not_the_official_result(con):
    official = record(con, 1, {1: 10, 2: 9}, [(1, 2)])
    stl.settle_week(con, CID, 1)
    corrected = record(con, 1, {1: 8, 2: 9}, [(1, 2)])          # team 1 loses two carries: result flips
    assert corrected != official
    assert stl.week_state(con, CID, 1)["official_run"] == official
    note = stl.correction_notice(con, CID, 1)
    assert note["would_flip"] and note["official_result_changed"] is False
    results, basis = stl.official_results(con, CID)
    assert basis == {1: "official"}
    assert {r.team: r.forced_result for r in results} == {"1": "W", "2": "L"}


def test_only_an_audited_ruling_moves_an_official_result(con):
    record(con, 1, {1: 10, 2: 9}, [(1, 2)])
    stl.settle_week(con, CID, 1)
    corrected = record(con, 1, {1: 8, 2: 9}, [(1, 2)])
    with pytest.raises(stl.SettlementError):
        stl.commissioner_ruling(con, CID, 1, to_run_id=corrected, reason=" ", decided_by="commissioner")
    rid = stl.commissioner_ruling(con, CID, 1, to_run_id=corrected, reason="scorer error on a carry",
                                  decided_by="commissioner")
    assert stl.week_state(con, CID, 1)["official_run"] == corrected
    row = con.execute("SELECT * FROM rulings WHERE ruling_id=?", (rid,)).fetchone()
    assert row["reason"] == "scorer error on a carry" and row["from_run_id"] != row["to_run_id"]
    assert con.execute("SELECT how FROM official_results WHERE week=1").fetchone()["how"] == "RULING"


def test_unsettled_weeks_count_as_provisional_in_standings(con):
    record(con, 1, {1: 10, 2: 9}, [(1, 2)])
    stl.settle_week(con, CID, 1)
    record(con, 2, {1: 5, 2: 9}, [(1, 2)], status=wk.PROVISIONAL)
    _, basis = stl.official_results(con, CID)
    assert basis == {1: "official", 2: "provisional"}


def _season(con):
    # four teams; week 1: 1 beats 2, 3 beats 4; week 2: 1 beats 3, 2 beats 4 -> seeds 1, 2 or 3 by PF
    record(con, 1, {1: 12, 2: 10, 3: 11, 4: 9}, [(1, 2), (3, 4)])
    record(con, 2, {1: 12, 2: 10, 3: 11, 4: 9}, [(1, 3), (2, 4)])
    for w in (1, 2):
        stl.settle_week(con, CID, w)


def test_seeding_needs_every_regular_week_locked_and_never_reseeds(con):
    record(con, 1, {1: 12, 2: 10, 3: 11, 4: 9}, [(1, 2), (3, 4)])
    stl.settle_week(con, CID, 1)
    record(con, 2, {1: 12, 2: 10, 3: 11, 4: 9}, [(1, 3), (2, 4)])
    with pytest.raises(stl.SettlementError):
        stl.freeze_seeding(con, CONFIG)
    stl.settle_week(con, CID, 2)
    seeds = stl.freeze_seeding(con, CONFIG)
    assert seeds == [1, 3, 2, 4]          # 2-0, then 1-1 teams by points for (3 has 22 vs 2's 20)
    record(con, 2, {1: 12, 2: 10, 3: 2, 4: 9}, [(1, 3), (2, 4)])   # a later correction
    assert stl.freeze_seeding(con, CONFIG) == seeds


def test_bracket_rounds_are_decided_from_official_results_and_frozen(con):
    _season(con)
    stl.freeze_seeding(con, CONFIG)
    assert sorted(stl.playoff_pairings(con, CONFIG, 3)) == [(1, 4), (3, 2)]
    # round 1: seed 1 (roster 1) ties seed 4 -> higher seed advances; seed 2 (roster 3) loses to roster 2
    record(con, 3, {1: 10, 2: 12, 3: 11, 4: 10}, [(1, 4), (2, 3)])
    stl.settle_week(con, CID, 3)
    games = stl.decide_round(con, CONFIG, 3)
    assert {g["winner"] for g in games} == {1, 2}
    assert stl.playoff_pairings(con, CONFIG, 4) == [(1, 2)]
    # a correction to round 1 after it was decided does not regenerate it
    record(con, 3, {1: 5, 2: 12, 3: 11, 4: 10}, [(1, 4), (2, 3)])
    assert stl.decide_round(con, CONFIG, 3) == games
    assert stl.correction_notice(con, CID, 3)["would_flip"]


def test_a_ruling_cannot_reseed_after_seeding(con):
    _season(con)
    stl.freeze_seeding(con, CONFIG)
    corrected = record(con, 1, {1: 1, 2: 10, 3: 11, 4: 9}, [(1, 2), (3, 4)])
    with pytest.raises(stl.SettlementError):
        stl.commissioner_ruling(con, CID, 1, to_run_id=corrected, reason="late fix", decided_by="commissioner")


def test_playoff_week_without_official_result_cannot_be_decided(con):
    _season(con)
    stl.freeze_seeding(con, CONFIG)
    record(con, 3, {1: 10, 2: 12, 3: 11, 4: 10}, [(1, 4), (2, 3)], status=wk.PROVISIONAL)
    with pytest.raises(stl.SettlementError):
        stl.decide_round(con, CONFIG, 3)


def big_loss():
    """One carry for 200 yards: -39.15 under v0.2, worse than any vacancy here."""
    line = st.make_line(st.PLAYER, "00-Y", dict(rush_attempts=1, rush_yards=200), game_id="g")
    return {"p": wk.PlayerWeek("p", "Breakaway", ("RB",), "T", line, PLAYED)}


def test_a_forfeit_loses_its_playoff_game_whatever_its_points(con):
    _season(con)
    stl.freeze_seeding(con, CONFIG)
    # two RB slots: roster 1 starts two disasters, roster 4 one decent RB and
    # an empty slot (a forfeit), so the forfeiting team has more points. The
    # vacancy guard keeps the empty slot below every rostered score.
    second = {"q": wk.PlayerWeek("q", "Breakaway Two", ("RB",), "T", big_loss()["p"].line, PLAYED)}
    rosters = {1: {**big_loss(), **second}, 2: {**team(12), "q": team(10)["p"]}, 3: {**team(11), "q": team(9)["p"]},
               4: team(12)}
    w = wk.compute_week(3, rosters, [(1, 4), (2, 3)], RS, "CORE", ("RB", "RB"), {"RB": ("RB",)},
                        {"policy": "D", "margin": "2.00", "fallback": "-15.00"}, POOL)
    assert w.teams[4].total > w.teams[1].total and w.results[4]["result"] == "L"
    comp.record_week(con, CID, w, status=wk.FINAL, reasons=[], source_revisions={},
                     names={r: f"T{r}" for r in rosters})
    stl.settle_week(con, CID, 3)
    assert {g["winner"] for g in stl.decide_round(con, CONFIG, 3)} == {1, 2}


def test_a_ruling_cannot_change_a_decided_playoff_round(con):
    _season(con)
    stl.freeze_seeding(con, CONFIG)
    record(con, 3, {1: 10, 2: 12, 3: 11, 4: 10}, [(1, 4), (2, 3)])
    stl.settle_week(con, CID, 3)
    stl.decide_round(con, CONFIG, 3)
    corrected = record(con, 3, {1: 10, 2: 9, 3: 11, 4: 10}, [(1, 4), (2, 3)])
    with pytest.raises(stl.SettlementError):
        stl.commissioner_ruling(con, CID, 3, to_run_id=corrected, reason="late fix", decided_by="commissioner")


def test_the_unattended_cycle_settles_seeds_and_decides_rounds(con):
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[2] / "scripts" / "worstball_auto.py"
    spec = importlib.util.spec_from_file_location("worstball_auto", path)
    auto_script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(auto_script)
    record(con, 1, {1: 12, 2: 10, 3: 11, 4: 9}, [(1, 2), (3, 4)])
    record(con, 2, {1: 12, 2: 10, 3: 11, 4: 9}, [(1, 3), (2, 4)])
    record(con, 3, {1: 10, 2: 12, 3: 11, 4: 10}, [(1, 4), (2, 3)])
    plan = type("P", (), {"settle": [1, 2, 3]})()
    lines = []
    auto_script.settle_and_advance(CONFIG, con, plan, lines.append)
    assert stl.playoff_seeding(con, CID) is not None
    assert stl.playoff_pairings(con, CONFIG, 4) == [(1, 2)]
    assert any("decided" in x for x in lines)
    auto_script.settle_and_advance(CONFIG, con, plan, lines.append)      # idempotent
    assert sum("decided" in x for x in lines) == 1


def test_an_early_settlement_is_recorded_as_accelerated(con):
    comp.record_week(con, CID, week_result(1, {1: 10, 2: 9}, [(1, 2)]), status=wk.FINAL,
                     reasons=["settled early (2026-12-18T00:15+00:00, before the next roster lock)"],
                     source_revisions={}, names={1: "T1", 2: "T2"})
    stl.settle_week(con, CID, 1)
    assert con.execute("SELECT how FROM official_results WHERE week=1").fetchone()["how"] == "SETTLED_ACCELERATED"
