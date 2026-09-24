"""An award is given to a roster, whatever he typed to give it.

The winner box takes free text -- a team name, a slug, a player -- and the
team page used to find awards by matching that text against today's slug
or name. So a rename after the award moved it, and a manager taking the
old display name inherited it. The roster the text named is fixed at
decision time now, while the name typed and the names in force are the
same names; a row decided before that existed still matches by text, as
it always did.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
import pytest
from leaguepage.config import League, get_league
from leaguepage.desk import create_app
from leaguepage.publish import publish_assembled_issue
from leaguepage.site_build import AWARD_NAMES, build_site
from leaguepage.storage import Storage

from fixtures import approve, populate_league, populate_matchups
from season import stock_rosters, synthetic_adp

SEASON = "2027"
SURFEIT = get_league("surfeit")
AWARDS = f"/commissioner/surfeit/{SEASON}/issue/week-01/awards"
MOTW = AWARD_NAMES["manager-of-the-week"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(ib, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(mp, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(mp, "load_managers", lambda: {})
    monkeypatch.setattr(mp, "load_coalitions",
                        lambda: {"identities": {}, "coalitions": [], "relationships": []})
    import leaguepage.adp as adp_mod
    import leaguepage.team_analytics as ta_mod
    board = synthetic_adp(12)
    monkeypatch.setattr(adp_mod, "load_adp_for_league", lambda league, *a, **k: board)
    monkeypatch.setattr(ta_mod, "load_adp_for_league", lambda league, *a, **k: board)
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, SURFEIT, teams=10, rounds=3, picks="complete", season=SEASON)
        stock_rosters(s, SURFEIT, 10)
        s.set_meta("current_week", "1")
        for wk in (1, 2, 3):
            populate_matchups(s, SURFEIT, week=wk, teams=10,
                              scores={rid: 90.0 + rid + wk for rid in range(1, 11)})
    return db, tmp_path


def _publish_week_one(db, tmp_path, league: League = SURFEIT):
    with Storage(db) as s:
        for key in ("hardware", "ctp", "power", "tracks", "fades", "forceflow",
                    "blackbox", "false-assumptions", "branches", "draft-capsules"):
            s.set_issue_module(league_slug=league.slug, season=SEASON, issue_key="week-01",
                               module_key=key, included=0)
        ldir = tmp_path / "editorial" / SEASON / league.slug / "week-01" / "lowdown"
        ldir.mkdir(parents=True, exist_ok=True)
        (ldir / "lowdown.md").write_text("His words about week one.\n", encoding="utf-8")
        approve(s, league_slug=league.slug, season=SEASON, issue_key="week-01",
                module_key="lowdown", base_dir=tmp_path / "editorial")
        return publish_assembled_issue(s, league, SEASON, "week-01", week=1,
                                       published_dir=tmp_path / "published",
                                       base_dir=tmp_path / "editorial")


def _build(db, tmp_path):
    with Storage(db) as s:
        return build_site(s, out_dir=tmp_path / "dist",
                          published_dir=tmp_path / "published",
                          editorial_dir=tmp_path / "editorial")


def _team_page(tmp_path, slug: str) -> str:
    return (tmp_path / "dist" / "surfeit" / "team" / slug / "index.html").read_text(
        encoding="utf-8")


def _decide(client, award_key: str, winner: str, decision: str = "awarded"):
    r = client.post(AWARDS, data={"award_key": award_key, "decision": decision,
                                  "winner": winner, "note": ""},
                    follow_redirects=False)
    assert r.status_code == 303, r.text


def _decision(db, award_key: str, workflow: str = "week-01") -> dict:
    with Storage(db) as s:
        return s.get_award_decisions("surfeit", SEASON, workflow)[award_key]


def test_the_roster_is_fixed_when_the_award_is_decided(env):
    db, _tmp = env
    client = TestClient(create_app(db_path=db))
    _decide(client, "manager-of-the-week", "Team 3")
    dec = _decision(db, "manager-of-the-week")
    assert dec["winner"] == "Team 3", "his text is kept as typed"
    assert dec["winner_roster_id"] == 3

    # the slug names a roster too, as the placeholder promises
    _decide(client, "galaxy-brain", "team-7")
    assert _decision(db, "galaxy-brain")["winner_roster_id"] == 7


def test_a_player_or_free_text_names_no_roster(env):
    db, _tmp = env
    client = TestClient(create_app(db_path=db))
    _decide(client, "waiver-wire-heist", "Some Player", decision="manual")
    dec = _decision(db, "waiver-wire-heist")
    assert dec["winner"] == "Some Player" and dec["winner_roster_id"] is None


def test_a_name_two_teams_share_is_nobody(env):
    """Never guess: a shared name resolves to no roster rather than to
    whichever one sorts first."""
    db, _tmp = env
    with Storage(db) as s:
        s.set_public_team_name("surfeit", 5, "The Same Name")
        s.set_public_team_name("surfeit", 6, "The Same Name")
    client = TestClient(create_app(db_path=db))
    _decide(client, "escape-artist", "The Same Name")
    assert _decision(db, "escape-artist")["winner_roster_id"] is None


def test_an_award_stays_with_its_roster_through_a_rename(env):
    """Roster 3 wins as 'Team 3', is renamed The Third Estate, and roster 4
    takes the name Team 3. The cabinet stays on roster 3's page."""
    db, tmp = env
    client = TestClient(create_app(db_path=db))
    _decide(client, "manager-of-the-week", "Team 3")
    _publish_week_one(db, tmp)
    with Storage(db) as s:
        s.set_public_team_name("surfeit", 3, "The Third Estate")
        s.set_public_team_name("surfeit", 4, "Team 3")
    _build(db, tmp)
    assert MOTW in _team_page(tmp, "the-third-estate")
    assert MOTW not in _team_page(tmp, "team-3")


def test_a_row_decided_before_the_roster_was_recorded_matches_by_text(env):
    """The pre-existing rows on the live database have no roster. They
    keep the behaviour they had: today's slug or name, which is all they
    can offer. Stated here so the fallback is a decision, not an accident."""
    db, tmp = env
    with Storage(db) as s:
        s.set_award_decision(league_slug="surfeit", season=SEASON, workflow="week-01",
                             award_key="hard-luck-bastard", decision="awarded",
                             winner="Team 3")
    _publish_week_one(db, tmp)
    with Storage(db) as s:
        s.set_public_team_name("surfeit", 3, "The Third Estate")
        s.set_public_team_name("surfeit", 4, "Team 3")
    _build(db, tmp)
    hlb = AWARD_NAMES["hard-luck-bastard"]
    assert hlb in _team_page(tmp, "team-3"), "text matching, as before"
    assert hlb not in _team_page(tmp, "the-third-estate")


def test_the_draft_review_route_fixes_the_roster_too(env):
    db, _tmp = env
    client = TestClient(create_app(db_path=db))
    r = client.post(f"/commissioner/surfeit/{SEASON}/draft-review/award",
                    data={"award_key": "biggest-reach", "decision": "awarded",
                          "winner": "Team 2", "note": ""}, follow_redirects=False)
    assert r.status_code == 303, r.text
    assert _decision(db, "biggest-reach", workflow="draft")["winner_roster_id"] == 2


def test_a_winner_that_only_starts_with_a_team_name_is_nobody(env):
    """The heading resolver accepts a name he extended; a winner box does
    not, because a player whose name starts with a team's is a player."""
    db, _tmp = env
    client = TestClient(create_app(db_path=db))
    _decide(client, "escape-artist", "Team 3 Superfan")
    assert _decision(db, "escape-artist")["winner_roster_id"] is None
    _decide(client, "galaxy-brain", "Team 3")
    assert _decision(db, "galaxy-brain")["winner_roster_id"] == 3


def test_a_legacy_award_that_names_no_team_is_reported_by_the_build(env):
    """A pre-roster row whose text is a slug from a name since changed sits
    on no team page. The build says so instead of dropping it in silence."""
    db, tmp = env
    with Storage(db) as s:
        s.set_award_decision(league_slug="surfeit", season=SEASON, workflow="week-01",
                             award_key="hard-luck-bastard", decision="awarded",
                             winner="stafford-son")
        # a player is a legitimate winner and names no team on purpose
        s.set_award_decision(league_slug="surfeit", season=SEASON, workflow="week-01",
                             award_key="waiver-wire-heist", decision="manual",
                             winner="James Conner")
    _publish_week_one(db, tmp)
    out = _build(db, tmp)
    hit = [w for w in out["warnings"] if "stafford-son" in w]
    assert len(hit) == 1 and "no team page" in hit[0], out["warnings"]
    assert AWARD_NAMES["hard-luck-bastard"] in hit[0]
    assert not [w for w in out["warnings"] if "James Conner" in w]
