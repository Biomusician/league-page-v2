"""Imported research snapshots: fresh, stale, or absent.

Two outside tools feed the weekly briefs. What is pinned here: a snapshot
carries its own provenance, a file dated for another week is never treated
as this week's evidence, roster moves after the export make it stale, an
absent or unreadable source degrades to UNAVAILABLE instead of failing a
build, and no outside number ever reaches a brief without its source and
its date attached.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from leaguepage import cross_source, dfs_lab, fantasy_bot
from leaguepage import research_sources as rs
from leaguepage.config import League
from leaguepage.storage import Storage

from fixtures import add_players, populate_league, populate_matchups

LG = League(slug="d-test", display_name="D TEST", league_id="D1",
            theme="disco", subtitle="x", adp_source="")
SEASON = "2026"


def _iso(hours_ago: float = 0) -> str:
    return (dt.datetime.now(dt.timezone.utc)
            - dt.timedelta(hours=hours_ago)).isoformat()


def _fb_payload(*, week=3, season=SEASON, retrieved=None, league_slug="d-test", **over):
    body = {
        "source": rs.header(fantasy_bot.SOURCE_KEY, fantasy_bot.SOURCE_NAME,
                            retrieved_at=retrieved or _iso(2),
                            origin="Fantasy Bot export", tool_version="abc1234"),
        "league_slug": league_slug, "season": season, "week": week,
        "teams": {"1": {"team_name": "Team 1", "status_label": "contender",
                        "projected_points": 118.4, "strength_percentile": 0.82,
                        "needs": [{"position": "RB", "severity": "acute"}],
                        "replacement": {"RB": {"best_free_agent_proj": 7.8,
                                               "worst_starter_proj": 9.3,
                                               "scarcity_label": "thin"}}}},
        "players": {"p1": {"name": "Starter One", "position": "RB", "value": 40,
                           "percentile": 0.9, "roster_id": 1},
                    "p2": {"name": "Bench One", "position": "RB", "value": 60,
                           "percentile": 0.8, "roster_id": 1}},
        "ids": {"p1": {"mfl_id": "m1", "gsis_id": "g1"}},
        "sources": [{"name": "ktc", "fetched_at": _iso(3), "state": "fresh"}],
        "caveats": ["multi-FLEX replacement anchor inverts in this league"],
    }
    body.update(over)
    return body


def _dfs_payload(*, week=3, season=SEASON, retrieved=None, players=None, **over):
    body = {
        "source": rs.header(dfs_lab.SOURCE_KEY, dfs_lab.SOURCE_NAME,
                            retrieved_at=retrieved or _iso(2),
                            origin="dfs-lab export-week", tool_version="def5678"),
        "season": season, "week": week,
        "slate": {"slate_id": f"dk-nfl-classic-{season}-09-20-abc", "site": "draftkings"},
        "coverage": {"players_priced": 670, "players_projected": 388,
                     "excluded_note": "Sunday main slate only; Thursday and Monday absent."},
        "players": players if players is not None else [
            {"dk_player_id": "dk-1", "sleeper_id": "p1", "name": "Starter One",
             "position": "RB", "team": "AAA", "salary": 6200,
             "projections": {"open_model": 9.0}, "n_sources_priced": 1,
             "scoring": "draftkings", "mflid": "m1"},
            {"dk_player_id": "dk-2", "sleeper_id": "p2", "name": "Bench One",
             "position": "RB", "team": "BBB", "salary": 4800,
             "projections": {"open_model": 14.0, "fantasypros": 15.0},
             "n_sources_priced": 2, "disagreement_spread": 1.0,
             "scoring": "draftkings", "mflid": "m2"},
            {"dk_player_id": "dk-9", "name": "Unmatched Man", "position": "WR",
             "team": "CCC", "salary": 3000, "projections": {}, "n_sources_priced": 0},
        ],
        "unresolved": [{"name": "Unmatched Man", "team": "CCC", "reason": "no sleeper id"}],
        "warnings": [],
    }
    body.update(over)
    return body


def _write(tmp_path, kind, name, payload):
    path = tmp_path / kind / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


@pytest.fixture
def db(tmp_path):
    with Storage(tmp_path / "t.sqlite3") as s:
        populate_league(s, LG, teams=2, rounds=1, picks="none")
        add_players(s, {"p1": ("Starter One", "RB", 1), "p2": ("Bench One", "RB", 2)})
        s.save_rosters(LG.league_id, [{"roster_id": 1, "owner_id": "u1",
                                       "players": ["p1", "p2"]},
                                      {"roster_id": 2, "owner_id": "u2", "players": []}])
        s.set_public_team_name(LG.slug, 1, "Team 1 (HOP)")
        s.set_public_team_name(LG.slug, 2, "Team 2 (Juan)")
        populate_matchups(s, LG, week=2, teams=2, pairs=[(1, 2)],
                          scores={1: 100.0, 2: 90.0},
                          starters={1: ["p1"]},
                          players_points={1: {"p1": 4.0, "p2": 19.0}})
        yield s


# ----------------------------------------------------------- freshness

def test_a_current_snapshot_is_current(tmp_path, db):
    _write(tmp_path, "analytics", f"d-test-{SEASON}-week-03.json", _fb_payload())
    got = fantasy_bot.load(LG, SEASON, 3, base_dir=tmp_path, storage=db)
    assert got.state == rs.CURRENT and got.usable
    assert "Fantasy Bot: CURRENT" in got.brief_line()
    assert fantasy_bot.team(got, 1)["status_label"] == "contender"
    assert fantasy_bot.ids(got)["p1"]["mfl_id"] == "m1"
    assert fantasy_bot.caveats(got)[0].startswith("multi-FLEX")


def test_no_snapshot_is_unavailable_and_says_what_to_run(tmp_path, db):
    got = fantasy_bot.load(LG, SEASON, 3, base_dir=tmp_path, storage=db)
    assert got.state == rs.UNAVAILABLE and not got.usable
    assert "import_fantasy_bot.py" in got.brief_line()
    assert fantasy_bot.team(got, 1) == {}          # nothing invented
    assert fantasy_bot.evidence_lines(got, 1) == [got.brief_line()]


def test_an_unreadable_snapshot_is_absent_not_guessed(tmp_path, db):
    path = tmp_path / "analytics" / f"d-test-{SEASON}-week-03.json"
    path.parent.mkdir(parents=True)
    path.write_text("{ this is not json", encoding="utf-8")
    assert fantasy_bot.load(LG, SEASON, 3, base_dir=tmp_path, storage=db).state == rs.UNAVAILABLE


@pytest.mark.parametrize("over,expected", [
    ({"week": 2}, "dated for week 2"),
    ({"season": "2025"}, "dated for season 2025"),
])
def test_a_snapshot_for_another_week_or_season_is_stale(tmp_path, db, over, expected):
    _write(tmp_path, "analytics", f"d-test-{SEASON}-week-03.json", _fb_payload(**over))
    got = fantasy_bot.load(LG, SEASON, 3, base_dir=tmp_path, storage=db)
    assert got.state == rs.STALE and expected in got.reason


def test_an_old_snapshot_is_stale(tmp_path, db):
    _write(tmp_path, "analytics", f"d-test-{SEASON}-week-03.json",
           _fb_payload(retrieved=_iso(400)))
    got = fantasy_bot.load(LG, SEASON, 3, base_dir=tmp_path, storage=db)
    assert got.state == rs.STALE and "window" in got.reason
    assert "STALE" in got.brief_line()


def test_a_snapshot_with_no_retrieval_time_cannot_claim_freshness(tmp_path, db):
    payload = _fb_payload()
    payload["source"]["retrieved_at"] = None
    _write(tmp_path, "analytics", f"d-test-{SEASON}-week-03.json", payload)
    got = fantasy_bot.load(LG, SEASON, 3, base_dir=tmp_path, storage=db)
    assert got.state == rs.STALE and "no retrieval time" in got.reason


def test_roster_moves_after_the_export_make_it_stale(tmp_path, db):
    _write(tmp_path, "analytics", f"d-test-{SEASON}-week-03.json",
           _fb_payload(retrieved=_iso(5)))
    assert fantasy_bot.load(LG, SEASON, 3, base_dir=tmp_path, storage=db).state == rs.CURRENT
    made = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)
    db.save_transactions(LG.league_id, 3, [
        {"transaction_id": "t1", "type": "waiver", "status": "complete",
         "created": int(made.timestamp() * 1000), "adds": {"p9": 1}}])
    got = fantasy_bot.load(LG, SEASON, 3, base_dir=tmp_path, storage=db)
    assert got.state == rs.STALE and "roster move" in got.reason


def test_another_leagues_file_is_never_read_as_this_leagues(tmp_path, db):
    _write(tmp_path, "analytics", f"d-test-{SEASON}-week-03.json",
           _fb_payload(league_slug="s-test"))
    got = fantasy_bot.load(LG, SEASON, 3, base_dir=tmp_path, storage=db)
    assert got.state == rs.STALE and "s-test" in got.reason


# --------------------------------------------------------------- DFS

def test_the_dfs_week_reads_back_with_its_scoring_attached(tmp_path):
    _write(tmp_path, "dfs", f"{SEASON}-week-03.json", _dfs_payload())
    got = dfs_lab.load(SEASON, 3, base_dir=tmp_path)
    assert got.usable
    rows = dfs_lab.by_sleeper_id(got)
    assert set(rows) == {"p1", "p2"}               # the unmatched man stays out
    assert dfs_lab.unresolved(got)[0]["reason"] == "no sleeper id"
    line = dfs_lab.player_line(rows["p2"])
    assert "DraftKings scoring, not this league's" in line
    assert "projected 14.5" in line                # the mean of its two sources


def test_an_unpriced_player_is_not_a_player_projected_to_score_nothing(tmp_path):
    _write(tmp_path, "dfs", f"{SEASON}-week-03.json", _dfs_payload())
    got = dfs_lab.load(SEASON, 3, base_dir=tmp_path)
    unpriced = [r for r in dfs_lab.rows(got) if r["dk_player_id"] == "dk-9"][0]
    assert dfs_lab.projection(unpriced) is None
    assert "no source priced him" in dfs_lab.player_line(unpriced)


def test_a_slate_from_another_week_is_stale_however_fresh_the_file(tmp_path):
    _write(tmp_path, "dfs", f"{SEASON}-week-03.json", _dfs_payload(week=2, retrieved=_iso(0.1)))
    got = dfs_lab.load(SEASON, 3, base_dir=tmp_path)
    assert got.state == rs.STALE and "week 2" in got.reason


def test_players_off_the_slate_are_reported_not_silently_dropped(tmp_path):
    _write(tmp_path, "dfs", f"{SEASON}-week-03.json", _dfs_payload())
    got = dfs_lab.load(SEASON, 3, base_dir=tmp_path)
    lines = dfs_lab.evidence_lines(got, ["p1", "p2", "p404"])
    assert any("not on this slate" in x and "Thursday and Monday" in x for x in lines)


# ------------------------------------------------------ cross-source

def test_the_bench_case_needs_all_three_sources_to_agree(tmp_path, db):
    _write(tmp_path, "analytics", f"d-test-{SEASON}-week-03.json", _fb_payload())
    _write(tmp_path, "dfs", f"{SEASON}-week-03.json", _dfs_payload())
    fb = fantasy_bot.load(LG, SEASON, 3, base_dir=tmp_path, storage=db)
    dfs = dfs_lab.load(SEASON, 3, base_dir=tmp_path)
    found = cross_source.observations(db, LG, SEASON, 3, fb=fb, dfs=dfs)
    kinds = {o.kind for o in found}
    assert "lineup_pressure" in kinds
    pressure = next(o for o in found if o.kind == "lineup_pressure")
    assert pressure.subject == "Bench One" and pressure.roster_id == 1
    joined = " ".join(pressure.lines)
    assert "projects Bench One at 14.5" in joined          # the DFS view
    assert "values Bench One above" in joined              # the analytics view
    assert "19.0 on the bench against 4.0" in joined       # what actually happened
    assert any(r.startswith("dfs_lab:") for r in pressure.refs)
    assert any(r.startswith("fantasy_bot:") for r in pressure.refs)


def test_a_season_long_hole_this_week_hides(tmp_path, db):
    _write(tmp_path, "analytics", f"d-test-{SEASON}-week-03.json", _fb_payload())
    _write(tmp_path, "dfs", f"{SEASON}-week-03.json", _dfs_payload())
    db.save_rosters(LG.league_id, [{"roster_id": 1, "owner_id": "u1",
                                    "players": ["p1", "p2"]}])
    populate_matchups(db, LG, week=2, teams=2, pairs=[(1, 2)],
                      scores={1: 100.0, 2: 90.0}, starters={1: ["p1"]},
                      players_points={1: {"p1": 4.0, "p2": 19.0}})
    fb = fantasy_bot.load(LG, SEASON, 3, base_dir=tmp_path, storage=db)
    dfs = dfs_lab.load(SEASON, 3, base_dir=tmp_path)
    found = cross_source.observations(db, LG, SEASON, 3, fb=fb, dfs=dfs)
    covered = [o for o in found if o.kind == "weakness_covered_this_week"]
    assert covered and "RB hole is real" in covered[0].headline
    assert "the weakness stays" in " ".join(covered[0].lines).lower()


def test_no_comparison_is_made_when_a_source_is_stale(tmp_path, db):
    _write(tmp_path, "analytics", f"d-test-{SEASON}-week-03.json", _fb_payload())
    _write(tmp_path, "dfs", f"{SEASON}-week-03.json", _dfs_payload(week=2))
    fb = fantasy_bot.load(LG, SEASON, 3, base_dir=tmp_path, storage=db)
    dfs = dfs_lab.load(SEASON, 3, base_dir=tmp_path)
    found = cross_source.observations(db, LG, SEASON, 3, fb=fb, dfs=dfs)
    assert not [o for o in found if o.kind == "lineup_pressure"]
    block = cross_source.brief_block(fb, dfs, found)
    assert "DFS Tournament Lab: STALE" in block and "dated for week 2" in block


def test_the_block_always_states_both_sources_even_with_neither_present(tmp_path, db):
    fb = fantasy_bot.load(LG, SEASON, 3, base_dir=tmp_path, storage=db)
    dfs = dfs_lab.load(SEASON, 3, base_dir=tmp_path)
    block = cross_source.brief_block(fb, dfs, [])
    assert "Fantasy Bot: UNAVAILABLE" in block
    assert "DFS Tournament Lab: UNAVAILABLE" in block
    assert "Do not manufacture one." in block
    # the hierarchy is stated every time, so an outside number never wins
    assert "Real results and current ownership always win." in block


# --------------------------------------------- into the weekly packets

def test_the_week_packet_carries_ownership_and_the_outside_evidence(tmp_path, db, monkeypatch):
    """The briefs Claude reads must state ownership and both sources'
    freshness, whether or not either source has been imported."""
    import leaguepage.matchup_packet as mp
    from leaguepage.matchup_packet import build_weekly_packet

    monkeypatch.setattr(mp, "load_managers", lambda: {})
    monkeypatch.setattr(mp, "load_coalitions",
                        lambda: {"identities": {}, "coalitions": [], "relationships": []})
    monkeypatch.setattr(rs, "REFDATA_DIR", tmp_path / "refdata")
    populate_matchups(db, LG, week=3, teams=2, pairs=[(1, 2)])
    root = build_weekly_packet(db, LG, 3, base_dir=tmp_path / "editorial")

    own = (root / "generated" / "ownership.md").read_text(encoding="utf-8")
    assert "Starter One" in own and "## HOP" in own
    assert "(free agent)" in own                     # the convention is stated

    week = (root / "generated" / cross_source.FILE_NAME).read_text(encoding="utf-8")
    assert "Fantasy Bot: UNAVAILABLE" in week and "DFS Tournament Lab: UNAVAILABLE" in week

    _write(tmp_path / "refdata", "analytics", f"d-test-{SEASON}-week-03.json", _fb_payload())
    _write(tmp_path / "refdata", "dfs", f"{SEASON}-week-03.json", _dfs_payload())
    root = build_weekly_packet(db, LG, 3, base_dir=tmp_path / "editorial")
    brief = sorted((root / "matchups").glob("*/generated/cross_source.md"))[0].read_text(
        encoding="utf-8")
    assert "Fantasy Bot: CURRENT" in brief
    assert "team status: contender" in brief          # the season-long view
    assert "DraftKings scoring, not this league's" in brief
    assert "Real results and current ownership always win." in brief
    # and the matchup's own AUTHORING points at it
    authoring = sorted((root / "matchups").glob("*/generated/AUTHORING.md"))[0].read_text(
        encoding="utf-8")
    assert "cross_source.md" in authoring
