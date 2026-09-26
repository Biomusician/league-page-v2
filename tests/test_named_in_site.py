"""The "Named in" index on the built site, end to end: preview headings
carry their game's id, the issue page carries one hidden line per team,
the home card links the reader to his own sections, and a team page can
enrol a reader who arrived by shared link.
"""
from __future__ import annotations

import json
import re

import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
from leaguepage.config import get_league
from leaguepage.site_build import build_site
from leaguepage.storage import Storage

from fixtures import populate_league, populate_matchups
from season import stock_rosters, synthetic_adp

SEASON = "2027"
DISCO = get_league("disco")


def _snapshot(published_dir, issue_key, week):
    sections = [
        {"module_key": "lowdown", "title": "The Lowdown", "credit": "by the Commissioner",
         "content_md": "## A title\n\nTeam 3 started the wrong quarterback again. Enough said.",
         "provenance": None},
        {"module_key": "ctp", "title": "Common Tactical Picture", "credit": None,
         "content_md": ("### Team 1 (2-0) vs. Team 2 (1-1)\n\nA game about nothing.\n\n"
                        "### Team 3 (0-2) vs. Team 4 (1-1)\n\nAnother game, 23.76 points apart.\n\n"
                        "### Team 5 (1-1) against Team 6 (0-2)\n\nA heading nobody froze."),
         "provenance": None},
        {"module_key": "hardware", "title": "Hardware", "credit": None,
         "content_md": "Everybody got a trophy: " + ", ".join(f"Team {r}" for r in range(1, 13)) + ".",
         "provenance": None},
        {"module_key": "fades", "title": "Fades", "credit": None,
         "content_md": "Nobody from Team 4 here; a quick dip for everyone else.",
         "provenance": None},
    ]
    snap = {"league": DISCO.slug, "season": SEASON, "issue_key": issue_key,
            "issue_label": "Week 02", "published_at": "2027-09-16T01:39:00+00:00",
            "sections": sections,
            "matchups": [{"heading": "Team 1 (2-0) vs. Team 2 (1-1)", "key": f"{week}:1:2",
                          "roster_ids": [1, 2], "names": ["Team 1", "Team 2"]},
                         {"heading": "Team 3 (0-2) vs. Team 4 (1-1)", "key": f"{week}:3:4",
                          "roster_ids": [3, 4], "names": ["Team 3", "Team 4"]},
                         {"heading": "Team 5 vs. Team 6", "key": f"{week}:5:6",
                          "roster_ids": [5, 6], "names": ["Team 5", "Team 6"]}],
            "teams": [{"roster_id": rid, "public_name": f"Team {rid}",
                       "source": "sleeper-team-name", "confirmed_at": None,
                       "slug": f"team-{rid}"} for rid in range(1, 13)],
            "inputs": {}}
    path = published_dir / DISCO.slug / SEASON / f"{issue_key}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snap), encoding="utf-8")


def _build(tmp_path, monkeypatch):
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
        populate_league(s, DISCO, teams=12, rounds=3, picks="complete", season=SEASON)
        stock_rosters(s, DISCO, 12)
        for wk in (1, 2):
            populate_matchups(s, DISCO, week=wk, teams=12,
                              scores={rid: 90.0 + rid + wk for rid in range(1, 13)})
        populate_matchups(s, DISCO, week=3, teams=12)
        s.set_meta("current_week", "3")
        _snapshot(tmp_path / "published", "week-02", 2)
        build_site(s, out_dir=tmp_path / "dist", published_dir=tmp_path / "published",
                   editorial_dir=tmp_path / "editorial", leagues=[DISCO])
    return tmp_path / "dist" / "disco"


def test_preview_headings_carry_their_games_id_and_the_prose_is_untouched(tmp_path, monkeypatch):
    dist = _build(tmp_path, monkeypatch)
    page = (dist / SEASON / "week-02" / "index.html").read_text(encoding="utf-8")
    assert '<h3 id="game-1-2">' in page and '<h3 id="game-3-4">' in page
    assert "23.76 points apart" in page


def test_the_issue_page_carries_one_hidden_named_in_line_per_named_team(tmp_path, monkeypatch):
    dist = _build(tmp_path, monkeypatch)
    page = (dist / SEASON / "week-02" / "index.html").read_text(encoding="utf-8")
    strip = re.search(r'<p class="meta named" data-named hidden>.*?</p>', page, re.S).group(0)
    spans = re.findall(r'<span data-team="([^"]+)" data-team-name="[^"]+" hidden>(.*?)</span>', strip, re.S)
    by_slug = {slug: inner for slug, inner in spans}
    assert 'href="#game-3-4">Game preview</a>' in by_slug["team-3"]
    assert 'href="#lowdown">The Lowdown</a>' in by_slug["team-3"]
    assert 'href="#fades">Fades</a>' in by_slug["team-4"]
    assert "Fades" not in by_slug["team-3"]       # "dip" is not a team
    assert "team-7" not in by_slug                # named nowhere, no line
    # his own game first, and a section that names all twelve names nobody
    assert by_slug["team-3"].index("Game preview") < by_slug["team-3"].index("The Lowdown")
    assert "Everybody got a trophy" in page
    assert all("Hardware" not in inner for inner in by_slug.values())
    # a heading the page could not give an id sends him to the section
    assert 'href="#ctp">Game preview</a>' in by_slug["team-5"]
    assert 'id="game-5-6"' not in page
    assert "hidden" in strip.split(">")[0]


def test_the_home_card_links_the_reader_to_his_own_sections(tmp_path, monkeypatch):
    dist = _build(tmp_path, monkeypatch)
    home = (dist / "index.html").read_text(encoding="utf-8")
    start = home.find('<div class="card" data-team="team-3"')
    card = home[start:home.find('<div class="card" data-team=', start + 10)]
    assert "<dt>Named in Week 02</dt>" in card
    assert f'href="{SEASON}/week-02/index.html#game-3-4">Game preview</a>' in card
    assert f'href="{SEASON}/week-02/index.html#lowdown">The Lowdown</a>' in card
    assert "<dt>Named in Week 02</dt>" in card
    start7 = home.find('<div class="card" data-team="team-7"')
    card7 = home[start7:home.find('<div class="card" data-team=', start7 + 10)]
    assert "<dt>Named in" not in card7


def test_a_team_page_can_enrol_a_reader_and_the_control_degrades_to_a_link(tmp_path, monkeypatch):
    dist = _build(tmp_path, monkeypatch)
    page = (dist / "team" / "team-3" / "index.html").read_text(encoding="utf-8")
    m = re.search(r'<p class="pickme" data-pick-here="team-3"><a href="([^"]+)"\s+data-pick-team="team-3">This is my team</a>', page)
    assert '<p class="pickme" data-mine-here="team-3" hidden>Your team' in page
    assert m and m.group(1) == "../../index.html#myteam"
    js = (dist.parent / "assets" / "myteam.js").read_text(encoding="utf-8")
    assert "data-pick-here" in js and "data-mine-here" in js and "data-named" in js


def test_the_home_description_is_his_opening_sentence_not_a_machine_line(tmp_path, monkeypatch):
    dist = _build(tmp_path, monkeypatch)
    home = (dist / "index.html").read_text(encoding="utf-8")
    desc = re.search(r'<meta property="og:description" content="([^"]*)"', home).group(1)
    assert desc.startswith("Team 3 started the wrong quarterback again.")
    assert "REACH" not in desc and "STEAL" not in desc
