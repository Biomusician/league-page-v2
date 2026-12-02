"""Reports render only stored numbers, reconcile exactly, split safely; awards respect floors."""
from __future__ import annotations

import json
import sqlite3
from decimal import Decimal

import pytest

import wb_golden as g
from leaguepage.worstball import awards as aw
from leaguepage.worstball import competition as comp
from leaguepage.worstball import db, league_source, reports, rules
from leaguepage.worstball import weekly as wk

RS = rules.load_ruleset("balanced_v0.2")
D = Decimal
CONFIG = {"competition_id": "golden", "label": "FIXTURE", "name": "Golden League", "season": 2026,
          "profile": "CHARTED", "ruleset": "balanced_v0.2", "vacancy": {"policy": "C", "margin": "2.00"},
          "disclaimer": "Fixture data."}
POOL = {"QB": (D("-20.90"), "x"), "RB": (D("3.10"), "x"), "WR": (D("-8.70"), "x"), "TE": (D("-3.25"), "x"),
        "K": (D("11.00"), "x"), "DEF": (D("14.60"), "x")}
NAMES = {1: "Golden Liabilities", 2: "Opposition"}


def scored(tmp_path, bench=None, status=wk.FINAL):
    con = db.connect(tmp_path / "wb.sqlite3")
    comp.ensure_competition(con, CONFIG, RS)
    a = g.team_a(bench) if bench else g.team_a()
    w = wk.compute_week(5, {1: a, 2: g.team_b()}, [(1, 2)], RS, "CHARTED", g.SLOTS, g.ELIG, CONFIG["vacancy"], POOL)
    comp.record_week(con, "golden", w, status=status, reasons=["drops pending"] if status != wk.FINAL else [],
                     source_revisions={}, names=NAMES)
    return con


def test_team_report_reconciles_to_stored_total_and_has_every_section(tmp_path):
    con = scored(tmp_path)
    v = reports.week_view(con, CONFIG, 5)
    text = reports.render_team(v, v["teams"][1])
    for needle in ("GOLDEN LIABILITIES", "Week 5", "Opponent: Opposition (+80.70)", "Result: LOSS",
                   "Team score: +80.22", "Starting lineup".upper(), "BENCH", "LINEUP EXPLANATION",
                   "TEAM TOTAL RECONCILIATION", "Final total: +80.22", "Wil Ashby", "gameday inactive",
                   "FLEX: Fenn Rook 5.40 over Ross Kell 3.10", "no other eligible WR played"):
        assert needle in text, needle
    cats = v["teams"][1]["categories"]
    assert sum(cats.values()) == D("80.22")
    # every displayed contribution line multiplies out
    assert "Incompletion: 21 x 0.75 = +15.75" in text


def test_reconciliation_guard_refuses_a_tampered_total(tmp_path):
    con = scored(tmp_path)
    v = reports.week_view(con, CONFIG, 5)
    t = v["teams"][1]
    t["points"] = t["points"] + D("0.01")
    with pytest.raises(reports.ReconciliationError):
        reports.render_team(v, t)


def test_written_files_and_correction_report(tmp_path):
    con = scored(tmp_path)
    a = g.team_a(g.CORRECTED_BENCH_RB)
    w = wk.compute_week(5, {1: a, 2: g.team_b()}, [(1, 2)], RS, "CHARTED", g.SLOTS, g.ELIG, CONFIG["vacancy"], POOL)
    comp.record_week(con, "golden", w, status=wk.FINAL, reasons=[], source_revisions={}, names=NAMES)
    v = reports.week_view(con, CONFIG, 5)
    out = reports.write_week(v, tmp_path / "out", max_chars=400)
    names = sorted(p.name for p in out.iterdir())
    for f in ("league_chat.txt", "league_chat.md", "score_breakdown.json", "standings.txt", "awards.txt",
              "corrections.txt", "team_golden-liabilities.txt", "team_opposition.md", "scorecards.txt",
              "league_chat_extended.md"):
        assert f in names
    corr = (out / "corrections.txt").read_text(encoding="utf-8")
    assert "Ross Kell: 3.10 -> 6.20 (rush_attempt 10 -> 12, rush_yard 27 -> 20)" in corr
    assert "Golden Liabilities: 80.22 -> 81.02, L -> W" in corr
    chat = (out / "league_chat.txt").read_text(encoding="utf-8")
    assert "Golden Liabilities +81.02 beat Opposition +80.70, by 0.32" in chat
    assert "RESULT CHANGED: Golden Liabilities L -> W" in chat and "| FINAL" in chat
    data = json.loads((out / "score_breakdown.json").read_text(encoding="utf-8"))
    assert data["teams"]["1"]["points"] == "81.02"


def test_provisional_scores_are_marked(tmp_path):
    con = scored(tmp_path, status=wk.PROVISIONAL)
    v = reports.week_view(con, CONFIG, 5)
    chat = "\n".join(reports.render_chat(v, 1000))
    assert "PROVISIONAL" in chat and "80.70*" in chat and "drops pending" in chat


def test_split_only_between_sections_or_whole_lines():
    secs = [["HEAD", "a" * 50], ["RESULTS"] + [f"line {i} " + "x" * 30 for i in range(10)], ["TAIL", "z"]]
    msgs = reports.split_messages(secs, 120)
    assert all(len(m) <= 120 for m in msgs)
    joined_lines = [ln for m in msgs for ln in m.split("\n") if ln]
    for sec in secs:
        for line in sec[1:]:
            assert line in joined_lines            # no line was cut
    assert any(m.startswith("RESULTS (cont.)") for m in msgs)
    with pytest.raises(ValueError):
        reports.split_messages([["H", "y" * 200]], 120)


def P(name, total, pos="RB", team="T", **q):
    contribs = [{"rule_id": k, "quantity": v[0], "points": D(v[1]), "category": "inefficient_volume"}
                for k, v in q.items()]
    return {"name": name, "team_name": team, "nfl_team": "X", "position": pos, "total": D(total),
            "contributions": contribs}


def test_awards_use_opportunity_floors_and_omit_when_nobody_qualifies():
    starters = [
        P("One Carry", "0.65", rush_attempt=(1, "0.85"), rush_yard=(1, "-0.20")),     # below the floor
        P("Workhorse", "8.00", rush_attempt=(20, "17.00"), rush_yard=(45, "-9.00")),
        P("Top Dog", "20.00"),        # wins MVL, so Workhorse is free to win THE BRICK WALL
    ]
    got = {a["award"]: a for a in aw.weekly_awards(starters, [])}
    assert got["THE BRICK WALL"]["winner"].startswith("Workhorse")
    assert "THE BUTTERFINGER AWARD" not in got and "WIDE LEFT" not in got and "ACCIDENTAL COMPETENCE" not in got
    only_floor = aw.weekly_awards([starters[0]], [])
    assert all(a["award"] != "THE BRICK WALL" for a in only_floor)


def test_awards_are_deterministic_on_ties():
    a = [P("Bravo", "5.00"), P("Alpha", "5.00")]
    assert aw.weekly_awards(a, [])[0]["winner"].startswith("Alpha")
    assert aw.weekly_awards(list(reversed(a)), [])[0]["winner"].startswith("Alpha")


def test_league_source_is_read_only_and_never_returns_points(tmp_path):
    path = tmp_path / "league.sqlite3"
    raw = sqlite3.connect(path)
    raw.executescript("""
        CREATE TABLE matchups (league_id TEXT, week INTEGER, roster_id INTEGER, matchup_id INTEGER, points REAL,
                               data TEXT, fetched_at TEXT);
        CREATE TABLE team_names (league_slug TEXT, roster_id INTEGER, public_name TEXT, confirmed_at TEXT);
    """)
    for rid, mid in ((1, 1), (2, 1)):
        raw.execute("INSERT INTO matchups VALUES ('L', 3, ?, ?, 99.5, ?, '2026-10-01T00:00:00')",
                    (rid, mid, json.dumps({"players": ["a", "b"], "points": 99.5, "players_points": {"a": 9}})))
    raw.execute("INSERT INTO team_names VALUES ('lg', 1, 'Public One', 'x')")
    raw.commit()
    raw.close()
    con = league_source.connect(path)
    rosters = league_source.week_rosters(con, "L", 3)
    league_source.assert_no_points(rosters)
    assert league_source.pairings(con, "L", 3) == [(1, 2)]
    assert league_source.public_team_names(con, "lg", [1, 2]) == {1: "Public One", 2: "Roster 2"}
    with pytest.raises(sqlite3.OperationalError):
        con.execute("INSERT INTO team_names VALUES ('lg', 3, 'x', 'y')")
    with pytest.raises(AssertionError):
        league_source.assert_no_points({"x": [{"points": 1}]})


def test_a_weeks_report_never_mentions_a_later_week(tmp_path):
    con = scored(tmp_path)
    later = wk.compute_week(6, {1: g.team_a(), 2: g.team_b()}, [(1, 2)], RS, "CHARTED", g.SLOTS, g.ELIG,
                            CONFIG["vacancy"], POOL)
    comp.record_week(con, "golden", later, status=wk.FINAL, reasons=[], source_revisions={}, names=NAMES)
    v5 = reports.week_view(con, CONFIG, 5)
    assert {h["week"] for h in v5["hall_of_shame"]} == {5}
    assert all(s["wins"] + s["losses"] + s["ties"] == 1 for s in v5["standings"])



@pytest.mark.parametrize("where", ["editorial/x.html", "published/disco/x.html", "site/index.html"])
def test_output_paths_refuse_league_page_trees(where):
    from leaguepage.config import REPO_ROOT
    with pytest.raises(ValueError):
        reports.safe_output_path(REPO_ROOT / where)
    assert reports.safe_output_path(REPO_ROOT / "data" / "worstball" / "x.html")


def test_one_award_per_player_per_week():
    star = P("Everything", "30.00", rush_attempt=(20, "40.00"), rush_yard=(10, "-10.00"))
    other = P("Next Up", "5.00", rush_attempt=(15, "12.75"), rush_yard=(30, "-7.75"))
    got = {a["award"]: a["winner"] for a in aw.weekly_awards([star, other], [])}
    assert got["MOST VALUABLE LIABILITY"].startswith("Everything")
    assert got["THE BRICK WALL"].startswith("Next Up")
