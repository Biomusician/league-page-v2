"""The front page as a page: what it leads with, and what it refuses to say.

Three things that shipped on the live site are pinned here. A score printed
for a week that was half played -- Surfeit's front page read "Final: 0 -
59.82", a team that had not kicked off against one that had. One of the
week's six games on the page while the build computed all six and threw
five away. And the words "Week 02" as the largest text on the page,
directly beneath a line that already said Week 02.
"""
from __future__ import annotations

import re

from fixtures import populate_matchups
from leaguepage.storage import Storage
from test_site_build import (SEASON, TEST_DISCO, _build, _publish_minimal,  # noqa: F401
                             site_env)

LOWDOWN = ("# The Lowdown\n\nIt is the best of times; it is the worst of "
           "times. Fantasy football is back and the table has opinions.\n")


def _home(db, tmp, *, half=None):
    _publish_minimal(db, tmp, TEST_DISCO, "week-02", LOWDOWN)
    if half is not None:
        # Thursday night: two rosters have played, ten have not.
        with Storage(db) as s:
            populate_matchups(s, TEST_DISCO, week=half, teams=12,
                              scores={1: 39.82, 2: 14.2})
    _build(db, tmp)
    return (tmp / "dist" / "disco" / "index.html").read_text(encoding="utf-8")


def _board(html: str) -> str:
    m = re.search(r'<section class="module board".*?</section>', html, re.S)
    return m.group(0) if m else ""


def test_the_board_carries_every_game_not_one(site_env):
    """site_build has always computed all six matchups. front_page read
    cards[0] and the other five were discarded."""
    html = _home(*site_env)
    board = _board(html)
    assert board, "no board on the front page"
    assert len(re.findall(r"<li>", board)) == 6
    # One link per game. Two to the same href gave a screen reader twelve
    # entries for six games and a keyboard twelve tab stops.
    assert len(re.findall(r'<a class="game', board)) == 6
    assert board.count("<a ") == 6


def test_a_half_played_week_shows_records_and_no_score(site_env):
    db, tmp = site_env
    with Storage(db) as s:
        s.set_meta("current_week", "4")
        populate_matchups(s, TEST_DISCO, week=4, teams=12,
                          scores={1: 39.82, 2: 14.2})
    html = _home(db, tmp)
    board = _board(html)
    assert board
    assert re.search(r"\d+-\d+ vs \d+-\d+", board), board[:400]
    assert "39.82" not in board and "14.2" not in board
    assert "in progress" in html.lower(), "the state line has to say so"


def test_a_finished_week_shows_its_scores(site_env):
    db, tmp = site_env
    with Storage(db) as s:
        s.set_meta("current_week", "3")
    html = _home(db, tmp)
    assert re.search(r"<b>[\d.]+ – [\d.]+</b>", _board(html)), _board(html)[:400]


def test_the_issue_label_is_not_the_biggest_thing_on_the_page(site_env):
    """With no headline of its own the h1 is the issue LABEL, and "Week 02"
    at 2.1rem was the largest text on the page and the least informative
    thing on it. It stays the h1; it stops shouting."""
    html = _home(*site_env)
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S)
    assert h1, html[:400]
    assert "labelonly" in h1.group(0), h1.group(0)
    assert len(re.findall(r"<h1", html)) == 1


def test_the_nav_carries_the_issue(site_env):
    """Nine destinations and not one of them was the thing this publishes."""
    html = _home(*site_env)
    nav = re.search(r'<nav class="leaguenav".*?</nav>', html, re.S).group(0)
    assert "this week&#39;s issue" in nav or "this week's issue" in nav, nav[:700]


def test_the_page_does_not_restate_the_nav_three_times(site_env):
    """'Go deeper' and 'Every team' were 474px of link list restating the
    nav forty pixels above them."""
    html = _home(*site_env)
    assert "Go deeper" not in html
    assert "Every team" not in html


def test_the_standings_table_is_not_a_dead_end(site_env):
    html = _home(*site_env)
    table = re.search(r"<table>.*?</table>", html, re.S)
    assert table, "no standings table"
    assert re.search(r'href="[^"]*team/[^"]+/index\.html"', table.group(0))
