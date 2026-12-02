"""Section 30 end to end: scores, lineup, team total, result, standings, correction, idempotence."""
from __future__ import annotations

from decimal import Decimal

import pytest

import wb_golden as g
from leaguepage.worstball import competition as comp
from leaguepage.worstball import db, rules, scoring
from leaguepage.worstball import standings as sd
from leaguepage.worstball import weekly as wk

RS = rules.load_ruleset("balanced_v0.2")
D = Decimal
VACANCY = {"policy": "C", "margin": "2.00", "fallback": "-15.00"}
POOL = {"QB": (D("-20.90"), "x"), "RB": (D("3.10"), "x"), "WR": (D("-8.70"), "x"), "TE": (D("-3.25"), "x"),
        "K": (D("11.00"), "x"), "DEF": (D("14.60"), "x")}
CONFIG = {"competition_id": "golden", "label": "FIXTURE", "profile": "CHARTED", "ruleset": "balanced_v0.2"}
NAMES = {1: "Golden Liabilities", 2: "Opposition"}


def compute(bench_rb=None):
    a = g.team_a(bench_rb) if bench_rb else g.team_a()
    return wk.compute_week(5, {1: a, 2: g.team_b()}, [(1, 2)], RS, "CHARTED", g.SLOTS, g.ELIG, VACANCY, POOL)


def test_golden_player_scores_lineup_and_total():
    w = compute()
    a = w.teams[1]
    expected = {"1001": "24.40", "1002": "11.00", "1003": "8.00", "1004": "9.28", "1005": "-8.70",
                "1006": "5.24", "1007": "5.40", "1008": "11.00", "AAA": "14.60",
                "1010": "-20.90", "1011": "3.10", "1012": "-3.25"}
    assert {k: scoring.fmt(a.scores[k].total) for k in expected} == expected
    assert a.lineup.starters == ("1001", "1002", "1003", "1004", "1005", "1006", "1007", "1008", "AAA")
    assert scoring.fmt(a.total) == "80.22"
    assert a.vacancies == []
    # the inactive WR and the no-opportunity WR are not free zeros: the -8.70 WR must start
    assert "1013" not in a.lineup.starters and "1014" not in a.lineup.starters
    assert sum(a.categories.values()) == a.total


def test_golden_result_and_standings():
    w = compute()
    assert scoring.fmt(w.teams[2].total) == "80.70"
    assert w.results[1]["result"] == "L" and w.results[2]["result"] == "W"


def test_correction_changes_flex_total_result_and_is_recorded(tmp_path):
    con = db.connect(tmp_path / "wb.sqlite3")
    comp.ensure_competition(con, CONFIG, RS)
    first = compute()
    run1, created = comp.record_week(con, "golden", first, status=wk.FINAL, reasons=[], source_revisions={},
                                     names=NAMES)
    assert created
    # idempotent: identical inputs write nothing
    again, created = comp.record_week(con, "golden", compute(), status=wk.FINAL, reasons=[], source_revisions={},
                                      names=NAMES)
    assert (again, created) == (run1, False)
    assert con.execute("SELECT COUNT(*) FROM score_runs").fetchone()[0] == 1

    corrected = compute(g.CORRECTED_BENCH_RB)
    a = corrected.teams[1]
    assert scoring.fmt(a.scores["1011"].total) == "6.20"
    assert a.lineup.starters[6] == "1011"            # FLEX moved to the corrected bench RB
    assert scoring.fmt(a.total) == "81.02"
    assert corrected.results[1]["result"] == "W"

    run2, created = comp.record_week(con, "golden", corrected, status=wk.FINAL, reasons=[],
                                     source_revisions={}, names=NAMES)
    assert created and run2 != run1
    rows = comp.run_rows(con, run2)
    assert rows["run"]["status"] == wk.CORRECTED and rows["run"]["supersedes_run_id"] == run1
    import json
    details = json.loads(rows["correction"]["details_json"])
    assert [p["sleeper_id"] for p in details["players"]] == ["1011"]
    assert details["players"][0]["stat_changes"] == {"rush_attempt": [10, 12], "rush_yard": [27, 20]}
    assert details["lineups"][0]["roster_id"] == 1
    assert {(t["roster_id"], t["old_result"], t["new_result"]) for t in details["result_flips"]} == \
        {(1, "L", "W"), (2, "W", "L")}
    # the original run is untouched
    old = comp.run_rows(con, run1)
    assert {r["roster_id"]: r["points"] for r in old["teams"]} == {1: "80.22", 2: "80.70"}
    # standings read the current run
    rec = sd.compute_standings(comp.season_results(con, "golden"))
    assert (rec["1"].wins, rec["2"].wins) == (1, 0)
    assert rec["1"].points_for == D("81.02")
    # rerunning the corrected week is a no-op
    assert comp.record_week(con, "golden", compute(g.CORRECTED_BENCH_RB), status=wk.FINAL, reasons=[],
                            source_revisions={}, names=NAMES) == (run2, False)


def test_final_week_cannot_be_silently_downgraded(tmp_path):
    con = db.connect(tmp_path / "wb.sqlite3")
    comp.record_week(con, "golden", compute(), status=wk.FINAL, reasons=[], source_revisions={}, names=NAMES)
    with pytest.raises(comp.CompetitionError):
        comp.record_week(con, "golden", compute(g.CORRECTED_BENCH_RB), status=wk.PROVISIONAL,
                         reasons=["drops pending"], source_revisions={}, names=NAMES)


def test_ruleset_cannot_change_under_a_competition(tmp_path):
    con = db.connect(tmp_path / "wb.sqlite3")
    comp.ensure_competition(con, CONFIG, RS)
    other = rules.with_coefficients(RS, {"rush_td": "-9.00"}, ruleset_id="balanced", version="0.2.0")
    with pytest.raises(comp.CompetitionError):
        comp.ensure_competition(con, CONFIG, other)


def test_vacancy_applies_when_nobody_eligible():
    a = g.team_a()
    del a["1008"]                                     # no kicker at all (the other K is on bye)
    w = wk.compute_week(5, {1: a, 2: g.team_b()}, [(1, 2)], RS, "CHARTED", g.SLOTS, g.ELIG, VACANCY, POOL)
    t = w.teams[1]
    assert t.lineup.starters[7] is None
    assert [(i, r.points) for i, r in t.vacancies] == [(7, D("9.00"))]   # worst K 11.00 - 2.00
    assert t.total == D("80.22") - D("11.00") + D("9.00")
    assert t.categories["baseline_adjustment"] == D("-7.00") + D("9.00")


def test_forfeit_policy_loses_regardless_of_points():
    a = g.team_a()
    del a["1008"]
    w = wk.compute_week(5, {1: a, 2: g.team_b()}, [(1, 2)], RS, "CHARTED", g.SLOTS, g.ELIG,
                        {"policy": "D", "margin": "-500"}, POOL)
    assert w.teams[1].total > w.teams[2].total and w.results[1]["result"] == "L"


def test_lock_is_immutable_without_audited_reason(tmp_path):
    con = db.connect(tmp_path / "wb.sqlite3")
    players = [{"sleeper_id": "1", "positions": ["QB"]}]
    v1 = comp.save_lock(con, "golden", 5, 1, players, lock_time="t", method="FIXTURE", evidence={})
    assert comp.save_lock(con, "golden", 5, 1, players, lock_time="t", method="FIXTURE", evidence={}) == v1
    with pytest.raises(comp.CompetitionError):
        comp.save_lock(con, "golden", 5, 1, players + [{"sleeper_id": "2", "positions": ["RB"]}],
                       lock_time="t", method="FIXTURE", evidence={})
    v2 = comp.save_lock(con, "golden", 5, 1, players + [{"sleeper_id": "2", "positions": ["RB"]}],
                        lock_time="t", method="FIXTURE", evidence={}, correction_reason="commissioner: late trade")
    assert v2 == 2 and comp.load_locks(con, "golden", 5)[1]["version"] == 2


def test_run_lock_blocks_overlapping_jobs(tmp_path):
    lock = tmp_path / "wb.lock"
    with db.run_lock(lock):
        with pytest.raises(db.AlreadyRunning):
            with db.run_lock(lock):
                pass
    with db.run_lock(lock):
        pass


def test_blocker_severity_is_structured_not_parsed_from_names():
    from leaguepage.worstball import stats as st
    a = g.team_a()
    # a bench WR literally named "Invalid Unknown" whose drops are still being charted
    a["1099"] = g.PlayerWeek("1099", "Invalid Unknown", ("WR",), "AAA",
                             st.make_line(st.PLAYER, "00-1099", dict(targets=3, receptions=1, rec_yards=4),
                                          status={"drops": st.NOT_YET_AVAILABLE}), g.PLAYED)
    w = wk.compute_week(5, {1: a, 2: g.team_b()}, [(1, 2)], RS, "CHARTED", g.SLOTS, g.ELIG, VACANCY, POOL)
    assert w.teams[1].provisional_reasons == [(wk.PROVISIONAL, "Invalid Unknown: drops not yet available")]



def test_a_zero_net_correction_to_a_final_week_is_itemized_not_an_error(tmp_path):
    con = db.connect(tmp_path / "wb.sqlite3")
    comp.record_week(con, "golden", compute(), status=wk.FINAL, reasons=[], source_revisions={}, names=NAMES)
    # 10/27 -> 14/44 is still 3.10: the stats changed, the score did not
    same_total = compute(dict(rush_attempts=14, rush_yards=44))
    assert same_total.teams[1].scores["1011"].total == D("3.10")
    run2, created = comp.record_week(con, "golden", same_total, status=wk.FINAL, reasons=[], source_revisions={},
                                     names=NAMES)
    assert created
    import json
    details = json.loads(comp.run_rows(con, run2)["correction"]["details_json"])
    assert details["players"][0]["stat_changes"] == {"rush_attempt": [10, 14], "rush_yard": [27, 44]}
    assert details["result_flips"] == []


def test_a_pairing_correction_with_unchanged_points_is_itemized(tmp_path):
    con = db.connect(tmp_path / "wb.sqlite3")
    rosters = {1: g.team_a(), 2: g.team_b(), 3: g.team_b(), 4: g.team_a()}
    first = wk.compute_week(5, rosters, [(1, 2), (3, 4)], RS, "CHARTED", g.SLOTS, g.ELIG, VACANCY, POOL)
    comp.record_week(con, "golden", first, status=wk.FINAL, reasons=[], source_revisions={}, names=NAMES)
    swapped = wk.compute_week(5, rosters, [(1, 3), (2, 4)], RS, "CHARTED", g.SLOTS, g.ELIG, VACANCY, POOL)
    run2, created = comp.record_week(con, "golden", swapped, status=wk.FINAL, reasons=[], source_revisions={},
                                     names=NAMES)
    import json
    teams = json.loads(comp.run_rows(con, run2)["correction"]["details_json"])["teams"]
    assert created and {t["roster_id"] for t in teams} == {1, 2, 3, 4}
