"""One view of the week's games, joined by roster id everywhere.

The board on the front page, the matchups page and the team pages used to
build the same cards three ways and join them on display strings: the
Desk's research slug, the "A vs B" label, a public name matched against
every other. Two teams with one name sent a reader to the wrong page.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
from leaguepage import matchup_view as mv
from leaguepage.config import get_league
from leaguepage.matchup_identity import matchup_key
from leaguepage.publish import ROUGH_DRAFT_MARKER, publish_assembled_issue
from leaguepage.site_build import build_site
from leaguepage.storage import Storage

from fixtures import approve, populate_league, populate_matchups
from season import stock_rosters, synthetic_adp

SEASON = "2027"
SURFEIT = get_league("surfeit")

NAMES = {1: {"name": "Alpha (A)"}, 2: {"name": "Bravo"}, 3: {"name": "Charlie"},
         4: {"name": "Delta"}}
SLUGS = {1: "alpha", 2: "bravo", 3: "charlie"}       # roster 4 has no slug


def team(rid, w, l, pts=None):
    return {"roster_id": rid, "record": {"wins": w, "losses": l}, "points": pts}


def scored(rids, *, slug, tags=(), prominence="STANDARD", override=None, pts=(None, None)):
    return {"matchup": {"matchup_slug": slug,
                        "teams": [team(rids[0], 1, 0, pts[0]), team(rids[1], 0, 1, pts[1])]},
            "tags": list(tags), "recommended_prominence": prominence,
            "state": {"prominence_override": override} if override else None,
            "story_memory": {}}


COMPUTED = {"scored": [
    scored([1, 2], slug="alpha-vs-bravo", tags=["Coalition Warfare"], prominence="STANDARD",
           override="FEATURE"),
    scored([3, 4], slug="charlie-vs-roster-4", prominence="MAJOR", pts=(101.5, 88.0)),
]}
PREVIEWS = {matchup_key(2, [1, 2]): {"heading": "Alpha vs Bravo",
                                     "body": "Alpha owns the doghouse this week and knows it.\n"}}


def test_the_key_is_the_roster_pair_and_the_anchor_is_display():
    views = mv.build_matchup_views(COMPUTED, 2, names=NAMES, slugs=SLUGS,
                                   previews=PREVIEWS, final=False)
    a, b = views
    assert [v.key for v in views] == ["2:1:2", "2:3:4"]
    assert a.anchor == "alpha-vs-bravo" and b.anchor == "charlie-vs-roster-4"
    assert a.names == "Alpha (A) vs Bravo" and a.records == "1-0 vs 0-1"
    assert a.packet_slug == "alpha-vs-bravo", "the Desk's name rides along, never joins"
    # a rename moves the anchor and the label; the key does not move
    renamed = mv.build_matchup_views(COMPUTED, 2, names={**NAMES, 2: {"name": "Zulu"}},
                                     slugs={**SLUGS, 2: "zulu"}, previews=PREVIEWS, final=False)
    assert renamed[0].key == a.key and renamed[0].anchor == "alpha-vs-zulu"


def test_sides_are_answered_by_id():
    views = mv.build_matchup_views(COMPUTED, 2, names=NAMES, slugs=SLUGS,
                                   previews=PREVIEWS, final=False)
    game = mv.view_for_roster(views, 4)
    assert game.key == "2:3:4"
    assert game.side_of(4).name == "Delta" and game.side_of(4).slug is None
    assert game.opponent_of(4).roster_id == 3 and game.opponent_of(4).slug == "charlie"
    assert game.opponent_of(9) is None and mv.view_for_roster(views, 9) is None


def test_prominence_orders_the_board_and_an_override_wins():
    views = mv.build_matchup_views(COMPUTED, 2, names=NAMES, slugs=SLUGS,
                                   previews=PREVIEWS, final=False)
    assert [v.prominence for v in views] == ["FEATURE", "MAJOR"]
    assert views[0].tags == ["Coalition Warfare"]


def test_the_score_is_the_line_only_when_the_week_is_complete():
    open_week = mv.build_matchup_views(COMPUTED, 2, names=NAMES, slugs=SLUGS,
                                       previews={}, final=False)[1]
    done = mv.build_matchup_views(COMPUTED, 2, names=NAMES, slugs=SLUGS,
                                  previews={}, final=True)[1]
    assert open_week.score == "101.5 – 88" and open_week.as_card(render_md=str)["final"] is False
    assert done.as_card(render_md=str)["final"] is True
    assert mv.build_matchup_views(COMPUTED, 2, names=NAMES, slugs=SLUGS,
                                  previews={}, final=True)[0].score is None


def test_his_preview_reaches_the_card_whole_and_a_blocked_one_does_not():
    views = mv.build_matchup_views(COMPUTED, 2, names=NAMES, slugs=SLUGS,
                                   previews=PREVIEWS, final=False)
    card = views[0].as_card(render_md=lambda s: f"<p>{s.strip()}</p>")
    assert card["preview_html"] == "<p>Alpha owns the doghouse this week and knows it.</p>"
    assert card["excerpt"] == "Alpha owns the doghouse this week and knows it."
    assert views[1].as_card(render_md=str)["preview_html"] is None
    blocked = {matchup_key(2, [1, 2]): {"heading": "x",
                                        "body": f"{ROUGH_DRAFT_MARKER}\nNot yet.\n"}}
    assert mv.build_matchup_views(COMPUTED, 2, names=NAMES, slugs=SLUGS,
                                  previews=blocked, final=False)[0].approved_text is None


def test_the_card_keeps_the_keys_the_templates_read():
    card = mv.build_matchup_views(COMPUTED, 2, names=NAMES, slugs=SLUGS,
                                  previews=PREVIEWS, final=False)[0].as_card(render_md=str)
    assert set(card) >= {"anchor", "names", "records", "score", "final", "tags",
                         "prominence", "preview_html", "excerpt", "prov"}
    assert card["key"] == "2:1:2" and "roster_ids" not in card, "the view answers by id; the card is what templates read"


def test_nothing_computed_is_nothing_shown():
    assert mv.build_matchup_views(None, 2, names=NAMES, slugs=SLUGS, previews={},
                                  final=False) == []


# ------------------------------------------------------------ the site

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


def _build(db, tmp_path):
    with Storage(db) as s:
        return build_site(s, out_dir=tmp_path / "dist",
                          published_dir=tmp_path / "published",
                          editorial_dir=tmp_path / "editorial")


def _publish(db, tmp_path, issue_key, week):
    with Storage(db) as s:
        for key in ("hardware", "ctp", "power", "tracks", "fades", "forceflow",
                    "blackbox", "false-assumptions", "branches", "draft-capsules"):
            s.set_issue_module(league_slug="surfeit", season=SEASON, issue_key=issue_key,
                               module_key=key, included=0)
        ldir = tmp_path / "editorial" / SEASON / "surfeit" / issue_key / "lowdown"
        ldir.mkdir(parents=True, exist_ok=True)
        (ldir / "lowdown.md").write_text(f"Words about {issue_key}.\n", encoding="utf-8")
        approve(s, league_slug="surfeit", season=SEASON, issue_key=issue_key,
                module_key="lowdown", base_dir=tmp_path / "editorial")
        return publish_assembled_issue(s, SURFEIT, SEASON, issue_key, week=week,
                                       published_dir=tmp_path / "published",
                                       base_dir=tmp_path / "editorial")


def test_two_teams_with_one_name_still_send_a_reader_to_the_right_opponent(env):
    """Rosters 1 and 3 both call themselves The Same Name. Roster 4 plays
    roster 3. The old join matched the label's other half against every
    public name and took the first hit: roster 1's page."""
    db, tmp = env
    with Storage(db) as s:
        s.set_public_team_name("surfeit", 1, "The Same Name")
        s.set_public_team_name("surfeit", 3, "The Same Name")
    _build(db, tmp)
    page = (tmp / "dist" / "surfeit" / "team" / "team-4" / "index.html").read_text(
        encoding="utf-8")
    nxt = re.search(r"<dt>Next</dt>.*?</dd>", page, re.S).group(0)
    assert 'team/the-same-name-3/index.html' in nxt
    assert 'team/the-same-name/index.html' not in nxt


def test_the_issue_for_the_week_on_the_board_carries_the_board_marked_live(env):
    db, tmp = env
    _publish(db, tmp, "week-01", 1)
    _build(db, tmp)
    page = (tmp / "dist" / "surfeit" / SEASON / "week-01" / "index.html").read_text(
        encoding="utf-8")
    assert "Week 1 on the board" in page and "The board is live" in page
    assert page.count("matchups/index.html#") >= 5

    # the board moves on; the old issue stays as published, without it
    with Storage(db) as s:
        s.set_meta("current_week", "2")
    _build(db, tmp)
    page = (tmp / "dist" / "surfeit" / SEASON / "week-01" / "index.html").read_text(
        encoding="utf-8")
    assert "on the board" not in page


def test_every_surface_reads_one_view(env):
    """The front page's board, the matchups page and the team pages agree
    on the same games in the same order."""
    db, tmp = env
    _build(db, tmp)
    home = (tmp / "dist" / "surfeit" / "index.html").read_text(encoding="utf-8")
    board = (tmp / "dist" / "surfeit" / "matchups" / "index.html").read_text(encoding="utf-8")
    home_board = re.search(r'<section class="module board".*?</section>', home, re.S).group(0)
    home_anchors = re.findall(r'matchups/index.html#([a-z0-9-]+)"', home_board)
    assert len(home_anchors) == 5
    for anchor in home_anchors:
        assert f'id="{anchor}"' in board
    team = (tmp / "dist" / "surfeit" / "team" / "team-1" / "index.html").read_text(
        encoding="utf-8")
    assert any(a in team for a in home_anchors)


def test_the_live_strip_shows_a_score_only_when_the_game_is_over():
    """A Thursday-night 39.8 - 0 beside 'in progress' reads as a final."""
    from leaguepage.site_build import _live_strip

    cards = [{"anchor": "a", "names": "A vs B", "records": "0-0 vs 0-0",
              "score": "39.8 \u2013 0", "final": False},
             {"anchor": "b", "names": "C vs D", "records": "1-0 vs 0-1",
              "score": "101 \u2013 90", "final": True}]
    strip = _live_strip(cards, 2, False)
    assert [c["score"] for c in strip["cards"]] == [None, "101 \u2013 90"]
