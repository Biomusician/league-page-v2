"""The public power page shows the newest PUBLISHED ranking and measures
movement against the previous published one.

It showed the Draft Issue's ranking with no movement while a newer week's
ranking had been published: the build looked up the current week's label
and a "preseason" label nothing writes.
"""
from __future__ import annotations

import re

import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
from leaguepage.config import get_league, week_of
from leaguepage.publish import publish_assembled_issue
from leaguepage.site_build import build_site
from leaguepage.storage import Storage

from fixtures import approve, populate_league, populate_matchups
from season import stock_rosters, synthetic_adp

SEASON = "2027"
DISCO = get_league("disco")
SURFEIT = get_league("surfeit")


def _env(tmp_path, monkeypatch):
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
        for lg, n in ((SURFEIT, 10), (DISCO, 12)):
            populate_league(s, lg, teams=n, rounds=3, picks="complete", season=SEASON)
            stock_rosters(s, lg, n)
            for wk in (1, 2):
                populate_matchups(s, lg, week=wk, teams=n,
                                  scores={rid: 90.0 + rid + wk for rid in range(1, n + 1)})
            populate_matchups(s, lg, week=3, teams=n)
        s.set_meta("current_week", "3")
    return db


def _publish(db, tmp_path, league, issue_key, text):
    with Storage(db) as s:
        for key in ("hardware", "ctp", "power", "tracks", "fades", "forceflow",
                    "blackbox", "false-assumptions", "branches", "draft-capsules"):
            s.set_issue_module(league_slug=league.slug, season=SEASON, issue_key=issue_key,
                               module_key=key, included=0)
        ldir = tmp_path / "editorial" / SEASON / league.slug / issue_key / "lowdown"
        ldir.mkdir(parents=True, exist_ok=True)
        (ldir / "lowdown.md").write_text(text, encoding="utf-8")
        approve(s, league_slug=league.slug, season=SEASON, issue_key=issue_key,
                module_key="lowdown", base_dir=tmp_path / "editorial")
        return publish_assembled_issue(s, league, SEASON, issue_key, week=week_of(issue_key),
                                       published_dir=tmp_path / "published",
                                       base_dir=tmp_path / "editorial")


def _build(db, tmp_path):
    with Storage(db) as s:
        return build_site(s, out_dir=tmp_path / "dist", published_dir=tmp_path / "published",
                          editorial_dir=tmp_path / "editorial")


def _ranking(s, label, order):
    s.save_power_rankings(DISCO.slug, SEASON, label,
                          [{"roster_id": rid, "rank": i + 1, "tier": 1 + i // 3, "note": None}
                           for i, rid in enumerate(order)])


# ------------------------------------------------------------ 1. power page

def test_the_power_page_shows_the_newest_published_ranking_with_movement(tmp_path, monkeypatch):
    db = _env(tmp_path, monkeypatch)
    _publish(db, tmp_path, DISCO, "week-01", "# The Lowdown\n\nWeek one.")
    _publish(db, tmp_path, DISCO, "week-02", "# The Lowdown\n\nWeek two.")
    with Storage(db) as s:
        _ranking(s, "week-01", list(range(1, 13)))
        _ranking(s, "week-02", [12] + list(range(1, 12)))     # roster 12 climbs 11
    _build(db, tmp_path)
    page = (tmp_path / "dist" / "disco" / "power" / "index.html").read_text(encoding="utf-8")
    assert "ranking (Week 02)" in page
    assert "Draft Issue" not in page.split("Where the model disagrees")[0]
    assert "Movement is since the Week 01 board" in page
    assert "up 11" in page
    assert page.count("down 1") == 11
    assert "Biggest climb:" in page and "12th to 1st" in page
    assert "Biggest fall:" in page and "1st to 2nd" in page


def test_a_ranking_that_has_not_been_published_never_shows_and_never_moves_the_arrows(
        tmp_path, monkeypatch):
    """Week 3's board is still his draft; the page shows week 2 measured
    against week 1, and the unpublished order leaks into nothing."""
    db = _env(tmp_path, monkeypatch)
    _publish(db, tmp_path, DISCO, "week-01", "# The Lowdown\n\nWeek one.")
    _publish(db, tmp_path, DISCO, "week-02", "# The Lowdown\n\nWeek two.")
    with Storage(db) as s:
        _ranking(s, "week-01", list(range(1, 13)))
        _ranking(s, "week-02", list(range(1, 13)))
        _ranking(s, "week-03", list(reversed(range(1, 13))))   # unpublished, reversed
    _build(db, tmp_path)
    page = (tmp_path / "dist" / "disco" / "power" / "index.html").read_text(encoding="utf-8")
    assert "ranking (Week 02)" in page
    assert not re.search(r'<span class="tag">(up|down) \d+</span>', page)   # nobody moved
    assert "Biggest" not in page


def test_week_one_is_not_measured_against_the_draft_issue(tmp_path, monkeypatch):
    """The Draft Issue's ranking is in draft-value units; the first weekly
    board has no predecessor to move from."""
    db = _env(tmp_path, monkeypatch)
    _publish(db, tmp_path, DISCO, "draft", "# The Lowdown\n\nDraft words.")
    _publish(db, tmp_path, DISCO, "week-01", "# The Lowdown\n\nWeek one.")
    with Storage(db) as s:
        _ranking(s, "week-01", list(reversed(range(1, 13))))
        # the Desk writes the Draft Issue's board as "preseason"; with one on
        # file, week 1 must still not move against it
        _ranking(s, "preseason", list(range(1, 13)))
    _build(db, tmp_path)
    page = (tmp_path / "dist" / "disco" / "power" / "index.html").read_text(encoding="utf-8")
    assert "ranking (Week 01)" in page
    assert "Movement is since" not in page and "Biggest" not in page


def test_a_table_board_carries_his_published_words_and_links_to_them(tmp_path, monkeypatch):
    """The week-2 board lives in the table with no notes; the argument for
    it is in the issue he published. The page printed a bare order and no
    way to the section."""
    db = _env(tmp_path, monkeypatch)
    order = [12] + list(range(1, 12))
    prose = "# The Lowdown\n\nWeek two.\n\n" + "\n\n".join(
        f"## {i + 1}. Team {rid}\n\nTeam {rid} capsule words for week two."
        for i, rid in enumerate(order))
    _publish(db, tmp_path, DISCO, "week-01", "# The Lowdown\n\nWeek one.")
    _publish(db, tmp_path, DISCO, "week-02", prose)
    with Storage(db) as s:
        _ranking(s, "week-01", list(range(1, 13)))
        _ranking(s, "week-02", order)
    _build(db, tmp_path)
    page = (tmp_path / "dist" / "disco" / "power" / "index.html").read_text(encoding="utf-8")
    assert "Team 12 capsule words for week two." in page
    assert 'Taken from\n<a href="../2027/week-02/index.html#lowdown">The Lowdown</a>' in page
    assert "in the Week 02 issue." in page
