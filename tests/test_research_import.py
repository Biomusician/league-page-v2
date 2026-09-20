"""Importing the two outside tools' exports.

What is pinned here: an export is only filed under the league and week it
actually describes, the translation into this repo's shapes happens in one
place, a DFS row reaches a Sleeper player by id or not at all, and nothing
about either tool's own team names or recommendations comes across.
"""
from __future__ import annotations

import json

import pytest

from leaguepage import dfs_lab, fantasy_bot
from leaguepage import research_sources as rs
from leaguepage.config import get_league

from scripts import import_dfs, import_fantasy_bot

DISCO = get_league("disco")
SEASON = "2026"


def _fb_export(**over):
    body = {
        "schema": 1, "kind": "fantasy_bot_league_evidence",
        "tool": {"name": "Fantasy Bot", "commit": "abc1234",
                 "generated_at": "2026-09-20T01:00:00+00:00"},
        "league": {"sleeper_league_id": DISCO.league_id, "name": "Disco",
                   "kind": "redraft", "scoring": "Superflex, Half PPR",
                   "superflex": True, "value_currency": "redraft", "teams": 12},
        "season": SEASON, "week": 3,
        "sources": [{"name": "ktc_dynasty", "fetched_at": "2026-09-20T00:00:00+00:00",
                     "label": "Fresh", "state": "FRESH", "detail": None}],
        "suppressed_features": {"replacement_value": "requires RotoBaller, which is unavailable"},
        "replacement": {"RB": {"best_free_agent_proj": 7.8, "worst_starter_proj": 9.3,
                               "scarcity_label": "Normal"}},
        "teams": {"1": {"team_name": "Manager1", "status_label": "contender",
                        "roster_strength_percentile": 82.0,
                        "projected_starters_points": 118.4,
                        "needs": [{"group": "RB", "label": "Critical Need",
                                   "weakest_starter": "Someone", "weakest_starter_proj": 6.1,
                                   "reasons": ["weakest starter projects 6.1/wk"]}],
                        "optimal_lineup": [{"slot": "QB", "player_id": "p1",
                                            "projected_points_week": None}],
                        "matchup": {"opponent_roster_id": 2, "projected_gap": 3.1,
                                    "label": "Near Even"}}},
        "players": {"p1": {"name": "Starter One", "position": "QB", "nfl_team": "AAA",
                           "roster_id": 1, "value": 40.0, "rank": 12.0,
                           "percentile": 90.0, "projected_points_week": None,
                           "source_disagreement": {"label": "Strong Consensus", "gap": 2},
                           "role": {"label": "Stable Role", "games": 3, "note": None}}},
        "ids": {"p1": {"gsis_id": "00-0000001", "pfr_id": None, "mfl_id": "13589",
                       "match_source": "dynastyprocess"}},
        "caveats": [{"id": "replacement_anchor_many_flex",
                     "text": "the WR replacement anchor inverts in this league",
                     "source": "README.md"}],
    }
    body.update(over)
    return body


def _dfs_export(**over):
    body = {
        "schema": 1, "kind": "dfs_lab_week_export", "scoring": "draftkings",
        "tool": {"name": "DFS Tournament Lab", "commit": "def5678",
                 "built_at": "2026-09-20T12:00:00+00:00"},
        "slate": {"slate_id": "dk-nfl-classic-2026-09-20-abc", "slate_date": "2026-09-20",
                  "season": 2026, "week": 3, "site": "DRAFTKINGS",
                  "mode": "PROSPECTIVE", "lock_at": "2026-09-20T17:00:00+00:00",
                  "game_count": 12, "team_count": 24, "player_count": 2},
        "as_of_cutoff": {"cutoff": "2026-09-20T17:00:00+00:00", "label": "lock"},
        "sources": [{"name": "fantasypros/projections_v2", "role": "projections",
                     "status": "CAPTURED", "independent": True, "rows": 400,
                     "pregame_admissible": True, "detail": None},
                    {"name": "open_model/rolling_average_w4", "role": "projections",
                     "independent": True, "rows": 0, "pregame_admissible": False,
                     "detail": "observed after the lock"}],
        "coverage": {"players_priced": 2, "players_projected": 1, "projected_pct": 0.5,
                     "excluded_note": "Sunday main slate only."},
        "players": [
            {"player_id": "dk-1", "dk_player_id": "1", "name": "Starter One",
             "team": "AAA", "opponent": "BBB", "position": "QB", "salary": 7000,
             "projections": {"fantasypros/projections_v2": 18.5}, "n_sources_priced": 1,
             "availability": {"status": "UNKNOWN_AVAILABILITY", "evidence_kind": None,
                              "as_of": None},
             "scoring": "draftkings", "mflid": "13589", "fpid": "17298"},
            {"player_id": "dk-2", "dk_player_id": "2", "name": "Nobody Known",
             "team": "CCC", "opponent": "DDD", "position": "WR", "salary": 3000,
             "projections": {"fantasypros/projections_v2": 6.0}, "n_sources_priced": 1,
             "availability": {"status": "UNKNOWN_AVAILABILITY"},
             "scoring": "draftkings", "mflid": "99999", "fpid": None},
        ],
        "unresolved": [], "warnings": [],
    }
    body.update(over)
    return body


@pytest.fixture
def refdata(tmp_path, monkeypatch):
    monkeypatch.setattr(rs, "REFDATA_DIR", tmp_path)
    return tmp_path


def _write(tmp_path, name, body):
    path = tmp_path / name
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


# --------------------------------------------------------- Fantasy Bot

def test_the_import_translates_into_this_repos_shapes(refdata, tmp_path, capsys):
    src = _write(tmp_path, "fb.json", _fb_export())
    assert import_fantasy_bot.main.__call__ is not None
    code = _run_fb(["--league", "disco", "--week", "3", "--from", str(src)])
    assert code == 0
    body = json.loads(fantasy_bot.snapshot_path("disco", SEASON, 3).read_text(encoding="utf-8"))
    assert body["kind"] == fantasy_bot.KIND and body["week"] == 3
    assert body["source"]["retrieved_at"] == "2026-09-20T01:00:00+00:00"
    assert body["source"]["origin"].startswith("Fantasy Bot")
    assert body["teams"]["1"]["strength_percentile"] == 0.82      # 0-100 becomes 0-1
    assert body["teams"]["1"]["needs"][0]["position"] == "RB"     # "group" becomes position
    assert body["players"]["p1"]["percentile"] == 0.9
    assert body["players"]["p1"]["projected_points"] is None      # a null stays null
    assert body["ids"]["p1"]["mfl_id"] == "13589"
    assert body["caveats"] == ["the WR replacement anchor inverts in this league"]
    assert body["warnings"] == ["replacement_value unavailable: requires RotoBaller, "
                                "which is unavailable"]


def test_the_other_tools_team_names_do_not_come_across(refdata, tmp_path):
    """It publishes the Sleeper team name, which a manager may have set to
    their own handle. This repo has its own confirmed public names."""
    src = _write(tmp_path, "fb.json", _fb_export())
    assert _run_fb(["--league", "disco", "--week", "3", "--from", str(src)]) == 0
    blob = fantasy_bot.snapshot_path("disco", SEASON, 3).read_text(encoding="utf-8")
    assert "Manager1" not in blob and "team_name" not in blob


def test_another_leagues_export_is_refused(refdata, tmp_path, capsys):
    export = _fb_export()
    export["league"]["sleeper_league_id"] = "SOMEONE-ELSE"
    src = _write(tmp_path, "fb.json", export)
    assert _run_fb(["--league", "disco", "--week", "3", "--from", str(src)]) == 2
    assert "Refusing to file another league's" in capsys.readouterr().err
    assert not fantasy_bot.snapshot_path("disco", SEASON, 3).exists()


def test_the_wrong_week_and_the_wrong_kind_are_refused(refdata, tmp_path):
    src = _write(tmp_path, "fb.json", _fb_export(week=4))
    assert _run_fb(["--league", "disco", "--week", "3", "--from", str(src)]) == 2
    other = _write(tmp_path, "other.json", {"kind": "something_else"})
    assert _run_fb(["--league", "disco", "--week", "3", "--from", str(other)]) == 2
    assert not fantasy_bot.snapshot_path("disco", SEASON, 3).exists()


# ---------------------------------------------------------------- DFS

def _run_fb(argv):
    import sys
    old = sys.argv
    sys.argv = ["import_fantasy_bot.py"] + argv
    try:
        return import_fantasy_bot.main()
    finally:
        sys.argv = old


def _run_dfs(argv):
    import sys
    old = sys.argv
    sys.argv = ["import_dfs.py"] + argv
    try:
        return import_dfs.main()
    finally:
        sys.argv = old


def test_a_dfs_row_reaches_a_player_by_id_or_not_at_all(refdata, tmp_path, capsys):
    _run_fb(["--league", "disco", "--week", "3", "--from",
             str(_write(tmp_path, "fb.json", _fb_export()))])
    src = _write(tmp_path, "dfs.json", _dfs_export())
    assert _run_dfs(["--week", "3", "--from", str(src)]) == 0
    body = json.loads(dfs_lab.snapshot_path(SEASON, 3).read_text(encoding="utf-8"))
    joined = {r["name"]: r.get("sleeper_id") for r in body["players"]}
    assert joined["Starter One"] == "p1"          # by MFL id, through the crosswalk
    assert joined["Nobody Known"] is None         # no id match, and no name matching
    assert body["coverage"]["players_joined"] == 1
    assert any("no imported Fantasy Bot crosswalk knows" in u["detail"]
               for u in body["unresolved"])
    assert "Sources excluded from every row: open_model/rolling_average_w4" in body["warnings"]
    # every row keeps its scoring label
    assert all(r["scoring"] == "draftkings" for r in body["players"])


def test_the_dfs_import_needs_a_crosswalk_before_it_can_join(refdata, tmp_path, capsys):
    """Two different problems, two different messages: no analytics at all,
    and analytics whose crosswalk carries no MyFantasyLeague ids."""
    src = _write(tmp_path, "dfs.json", _dfs_export())
    assert _run_dfs(["--week", "3", "--from", str(src)]) == 3
    assert "No Fantasy Bot analytics have been imported" in capsys.readouterr().err

    export = _fb_export()
    export["ids"]["p1"] = {"gsis_id": "00-0000001", "mfl_id": None,
                           "match_source": "sleeper_gsis"}
    _run_fb(["--league", "disco", "--week", "3", "--from",
             str(_write(tmp_path, "fb.json", export))])
    assert _run_dfs(["--week", "3", "--from", str(src)]) == 3
    assert "carry no MyFantasyLeague ids" in capsys.readouterr().err
    assert not dfs_lab.snapshot_path(SEASON, 3).exists()


def test_the_crosswalk_can_come_from_any_imported_week(refdata, tmp_path):
    """A player id map is not a weekly fact."""
    _run_fb(["--league", "disco", "--week", "3", "--from",
             str(_write(tmp_path, "fb.json", _fb_export()))])
    export = _dfs_export()
    export["slate"]["week"] = 5
    src = _write(tmp_path, "dfs5.json", export)
    assert _run_dfs(["--week", "5", "--from", str(src)]) == 0
    body = json.loads(dfs_lab.snapshot_path(SEASON, 5).read_text(encoding="utf-8"))
    assert body["coverage"]["players_joined"] == 1


def test_a_slate_from_another_week_is_never_filed_as_this_week(refdata, tmp_path):
    _run_fb(["--league", "disco", "--week", "3", "--from",
             str(_write(tmp_path, "fb.json", _fb_export()))])
    export = _dfs_export()
    export["slate"]["week"] = 2
    src = _write(tmp_path, "dfs.json", export)
    assert _run_dfs(["--week", "3", "--from", str(src)]) == 2
    assert not dfs_lab.snapshot_path(SEASON, 3).exists()


def test_a_retrospective_slate_says_so(refdata, tmp_path):
    _run_fb(["--league", "disco", "--week", "3", "--from",
             str(_write(tmp_path, "fb.json", _fb_export()))])
    export = _dfs_export()
    export["slate"]["mode"] = "RETROSPECTIVE"
    assert _run_dfs(["--week", "3", "--from",
                     str(_write(tmp_path, "dfs.json", export))]) == 0
    body = json.loads(dfs_lab.snapshot_path(SEASON, 3).read_text(encoding="utf-8"))
    assert any("after lock" in w for w in body["warnings"])


def test_the_imported_snapshots_read_back_through_the_adapters(refdata, tmp_path):
    _run_fb(["--league", "disco", "--week", "3", "--from",
             str(_write(tmp_path, "fb.json", _fb_export()))])
    _run_dfs(["--week", "3", "--from", str(_write(tmp_path, "dfs.json", _dfs_export()))])
    fb_state = fantasy_bot.load(DISCO, SEASON, 3)
    dfs_state = dfs_lab.load(SEASON, 3)
    assert fb_state.state in (rs.CURRENT, rs.STALE)       # dated, whichever it is
    assert fantasy_bot.team(fb_state, 1)["status_label"] == "contender"
    assert fantasy_bot.caveats(fb_state)
    assert dfs_lab.by_sleeper_id(dfs_state).get("p1", {}).get("salary") == 7000
    assert "DraftKings scoring" in dfs_lab.player_line(
        dfs_lab.by_sleeper_id(dfs_state)["p1"])


def test_the_export_is_found_by_league_id_not_by_file_name(refdata, tmp_path):
    """The two repos slug the same league differently; the Sleeper id is
    the thing that cannot be ambiguous."""
    import scripts.import_fantasy_bot as imp

    theirs = tmp_path / "exports"
    theirs.mkdir()
    (theirs / "some-other-league-2026-week-03.json").write_text(
        json.dumps(_fb_export(league={"sleeper_league_id": "NOT-OURS"})), encoding="utf-8")
    (theirs / "their-slug-for-us-2026-week-03.json").write_text(
        json.dumps(_fb_export()), encoding="utf-8")
    assert imp._find(theirs, DISCO.league_id, 3).name == "their-slug-for-us-2026-week-03.json"
    assert imp._find(theirs, DISCO.league_id, 4) is None
