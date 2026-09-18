"""The Peer and Near-Peer editor gives the note the room it needs.

The note is the writing that publishes, and as a one-line spreadsheet cell
it got the least space on the row. Each team is now a heading row (rank,
name, facts, tier) with the note in a full-width textarea beneath it. Same
table, same save, same rows: this is layout, and these tests pin that the
data underneath did not move.
"""
from __future__ import annotations

import html
import pathlib
import re

import pytest
from fastapi.testclient import TestClient

import leaguepage.config as cfg
import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
from leaguepage.config import get_league
from leaguepage.desk import create_app
from leaguepage.issue_builder import assemble_issue, power_content_md
from leaguepage.storage import Storage

from fixtures import populate_league, populate_matchups

SEASON = "2027"
LG = get_league("surfeit")
BASE = f"/commissioner/surfeit/{SEASON}/issue/week-01"
ROOM = f"{BASE}/room"
STANDALONE = f"/commissioner/surfeit/{SEASON}/rankings/week-01"


@pytest.fixture
def env(tmp_path, monkeypatch):
    ed = tmp_path / "editorial"
    monkeypatch.setattr(ib, "EDITORIAL_DIR", ed)
    monkeypatch.setattr(mp, "EDITORIAL_DIR", ed)
    monkeypatch.setattr(cfg, "PUBLISHED_DIR", tmp_path / "published")
    monkeypatch.setattr(mp, "load_managers", lambda: {})
    monkeypatch.setattr(mp, "load_coalitions",
                        lambda: {"identities": {}, "coalitions": [], "relationships": []})
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        populate_matchups(s, LG, week=1, teams=10,
                          scores={rid: 90.0 + rid for rid in range(1, 11)})
        s.set_meta("current_week", "1")
    idir = ed / SEASON / "surfeit" / "week-01"
    (idir / "lowdown").mkdir(parents=True)
    (idir / "lowdown" / "lowdown.md").write_text("# The Lowdown\n\nWords.\n",
                                                 encoding="utf-8")
    (idir / "sections").mkdir()
    return TestClient(create_app(db_path=db)), db


def _rids(db):
    with Storage(db) as s:
        return sorted(r["roster_id"] for r in s.get_rosters(LG.league_id))


def _notes(doc):
    """What each note box holds, as the browser will read it: the parser
    drops the one newline the template writes after the opening tag."""
    return {int(rid): html.unescape(body[1:] if body.startswith("\n") else body)
            for rid, body in re.findall(r'name="note_(\d+)"[^>]*>(.*?)</textarea>',
                                        doc, re.S)}


def _form(rids, **over):
    form = {"label": "week-01"}
    for i, rid in enumerate(rids, start=1):
        form.update({f"rank_{rid}": str(i), f"tier_{rid}": "1" if i <= 3 else "2",
                     f"note_{rid}": f"Note {rid}."})
    form.update(over)
    return form


def _rows(db):
    with Storage(db) as s:
        return {r["roster_id"]: r for r in s.get_power_rankings("surfeit", SEASON, "week-01")}


# ----------------------------------------------------------------- render

def test_every_team_gets_a_heading_row_and_a_note_box(env):
    client, db = env
    rids = _rids(db)
    for url in (ROOM, STANDALONE):
        doc = client.get(url).text
        assert doc.count('class="rb-team') == len(rids) == 10, url
        assert len(_notes(doc)) == 10
        for rid in rids:
            assert f'name="rank_{rid}"' in doc and f'name="tier_{rid}"' in doc
        # a textarea, never a one-line input, for the writing that publishes
        assert 'input type="text" name="note_' not in doc
        assert "<table" not in doc.split('class="rankboard"')[1].split("</form>")[0]


def test_existing_notes_load_exactly_as_stored(env):
    client, db = env
    tricky = {
        1: "Best score in the league by 26.86 and the most efficient lineup in it.",
        2: "Line one.\nLine two, after a break he typed.",
        3: "Quotes \"like this\", <angle brackets> & ampersands.",
        4: "\n".join(["A long note that runs on."] * 12),
    }
    with Storage(db) as s:
        s.save_power_rankings("surfeit", SEASON, "week-01", [
            {"roster_id": rid, "rank": rid, "tier": 1, "note": note}
            for rid, note in tricky.items()])
    for url in (ROOM, STANDALONE):
        shown = _notes(client.get(url).text)
        for rid, note in tricky.items():
            assert shown[rid] == note, (url, rid)


def test_loading_the_editor_writes_nothing(env):
    client, db = env
    with Storage(db) as s:
        s.save_power_rankings("surfeit", SEASON, "week-01",
                              [{"roster_id": 1, "rank": 1, "tier": 1, "note": "mine"}])
        before = (s.get_power_rankings("surfeit", SEASON, "week-01"),
                  s.get_prose_provenance("surfeit", SEASON, "week-01", "power"))
    client.get(ROOM)
    client.get(STANDALONE)
    with Storage(db) as s:
        after = (s.get_power_rankings("surfeit", SEASON, "week-01"),
                 s.get_prose_provenance("surfeit", SEASON, "week-01", "power"))
    assert before == after


# ------------------------------------------------------------------- save

@pytest.mark.parametrize("url", [f"{BASE}/edit/rankings", STANDALONE])
def test_a_multiline_note_saves_with_its_line_breaks(env, url):
    """A browser posts textarea line breaks as CRLF. They are stored as the
    newlines he typed; nothing else about the note changes."""
    client, db = env
    rids = _rids(db)
    typed = "First thought.\r\n\r\nSecond paragraph, after a blank line."
    client.post(url, data=_form(rids, **{f"note_{rids[0]}": typed}))
    assert _rows(db)[rids[0]]["note"] == "First thought.\n\nSecond paragraph, after a blank line."
    # and it comes back into the box exactly so
    assert _notes(client.get(ROOM).text)[rids[0]] == _rows(db)[rids[0]]["note"]


def test_editing_a_note_updates_one_row_and_nothing_else(env):
    client, db = env
    rids = _rids(db)
    client.post(f"{BASE}/edit/rankings", data=_form(rids))
    first = _rows(db)
    client.post(f"{BASE}/edit/rankings",
                data=_form(rids, **{f"note_{rids[4]}": "Rewritten in the box."}))
    second = _rows(db)
    assert len(second) == len(first) == 10          # no duplicate rows
    assert second[rids[4]]["note"] == "Rewritten in the box."
    # The board saves as a whole (every row's `updated_at` moves); what
    # each row says does not, except the one he edited.
    said = lambda r: (r["rank"], r["tier"], r["note"])  # noqa: E731
    for rid in rids:
        if rid != rids[4]:
            assert said(second[rid]) == said(first[rid])
    # the section publishes from that table, once
    with Storage(db) as s:
        power = next(x for x in assemble_issue(s, LG, SEASON, "week-01", week=1)["sections"]
                     if x["module_key"] == "power")
    assert power["content_md"].count("Rewritten in the box.") == 1


def test_rank_and_tier_still_save(env):
    client, db = env
    rids = _rids(db)
    client.post(f"{BASE}/edit/rankings", data=_form(rids))
    swapped = _form(rids, **{f"rank_{rids[0]}": "2", f"rank_{rids[1]}": "1",
                             f"tier_{rids[9]}": "4"})
    client.post(f"{BASE}/edit/rankings", data=swapped)
    rows = _rows(db)
    assert rows[rids[0]]["rank"] == 2 and rows[rids[1]]["rank"] == 1
    assert rows[rids[9]]["tier"] == 4
    # and the board reads back in the new order
    doc = client.get(STANDALONE).text
    order = [int(x) for x in re.findall(r'name="rank_(\d+)"', doc)]
    assert order[:2] == [rids[1], rids[0]]


# ----------------------------------------------------- publishing the note

def test_a_one_line_note_publishes_exactly_as_before():
    out = power_content_md(None, [{"roster_id": 1, "rank": 1, "tier": 1,
                                   "note": "One line."}], {1: "Team"})
    assert out == "1. **Team** · Peer Competition — One line."


def test_a_multiline_note_stays_inside_its_ranked_item():
    out = power_content_md(None, [{"roster_id": 1, "rank": 10, "tier": 2,
                                   "note": "First.\n\nSecond."}], {1: "Team"})
    assert out == "10. **Team** · Near-Peer Competition — First.\n\n    Second."


# ------------------------------------------------------------------ layout

def test_the_layout_contract():
    """The browser checks (no sideways scroll at 390px; a 955px note at
    1920 and 635px at 1440) were measured by hand. This pins what makes
    them true, so a later edit cannot quietly undo it."""
    src = pathlib.Path("templates/desk/_ranking_table.html").read_text(encoding="utf-8")
    assert "container-type:inline-size" in src         # sized by its column
    assert "@container (max-width: 26rem)" in src      # phone: stacked
    assert "@container (max-width: 44rem)" in src      # mid: tier under the name
    assert "overflow-x:hidden" in src and "white-space:pre-wrap" in src
    assert "field-sizing:content" in src and "min-height:4.2rem" in src
    assert 'e.key === "Enter"' in src                  # no accidental submit
    assert "beforeunload" in src                       # unsaved changes warn
    # one editor: both screens include the same partial
    for tpl in ("templates/desk/_section_card.html", "templates/desk/rankings.html"):
        assert 'include "desk/_ranking_table.html"' in pathlib.Path(tpl).read_text(
            encoding="utf-8")
