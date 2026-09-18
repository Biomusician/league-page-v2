"""Two dozen fields retyped a week, and twenty-six clicks to approve an issue.

Neither is a bug. Both are the difference between a Sunday evening that takes
forty minutes and one that takes two hours, which is the difference between a
newsletter that ships every week and one that does not.

Mutation testing runs against a fixture database. Nothing here touches the
real one, approves a real section, or writes a real ranking.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from leaguepage.config import get_league
from leaguepage.desk import _previous_ranking_label, create_app
from leaguepage.storage import Storage

from season import populate_season

SEASON = "2026"
DISCO = get_league("disco")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LEAGUEPAGE_AUTH_MODE", "off")
    db = tmp_path / "d.sqlite3"
    with Storage(db) as s:
        populate_season(s, DISCO, teams=12, weeks_played=4, current_week=4,
                        season=SEASON, seed=7)
        populate_season(s, get_league("surfeit"), teams=10, weeks_played=4,
                        current_week=4, season=SEASON, seed=8)
    return TestClient(create_app(db), follow_redirects=False), db


# --------------------------------------------------- which board is "prev"

@pytest.mark.parametrize("label,expected", [
    ("preseason", None),
    ("week-01", "preseason"),
    ("week-05", "week-04"),
    ("week-14", "week-13"),
    ("draft", None),
])
def test_a_week_is_compared_against_the_week_before_it(label, expected):
    """"Prev" was always the PRESEASON board, so week 5 compared itself
    against August and the movement arrows measured the wrong gap."""
    assert _previous_ranking_label(label) == expected


# ------------------------------------------------------ seeding the board

def _rankings(client, label):
    return client.get(
        f"/commissioner/disco/{SEASON}/rankings/{label}").text


def _values(html, prefix):
    return re.findall(rf'name="{prefix}_\d+"[^>]*value="([^"]*)"', html)


def _notes(html):
    """Note textareas' contents. The parser drops the one newline the
    template puts after the opening tag, so this does too."""
    return [body[1:] if body.startswith("\n") else body
            for body in re.findall(r'name="note_\d+"[^>]*>(.*?)</textarea>', html, re.S)]


def test_an_empty_board_is_seeded_from_the_previous_one(client):
    """Twenty-four fields retyped a week, with last week's board one page
    away."""
    c, db = client
    with Storage(db) as s:
        s.save_power_rankings("disco", SEASON, "week-03", [
            {"roster_id": rid, "rank": rid, "tier": 1 + rid // 4,
             "note": f"last week's words about {rid}"}
            for rid in range(1, 13)])
    page = _rankings(c, "week-04")
    assert "Nothing saved for week-04 yet" in page
    assert [v for v in _values(page, "rank") if v] == [str(i) for i in range(1, 13)]
    # Tiers are a dropdown of the four named tiers, seeded as selections.
    assert page.count("selected>") == 12
    assert "2 · Near-Peer Competition" in page


def test_the_commissioner_s_own_words_are_never_carried_forward(client):
    """A note is prose he wrote about a specific week. Copying it into the
    next issue under his name is not a convenience."""
    c, db = client
    with Storage(db) as s:
        s.save_power_rankings("disco", SEASON, "week-03", [
            {"roster_id": rid, "rank": rid, "tier": 1,
             "note": f"last week's words about {rid}"}
            for rid in range(1, 13)])
    page = _rankings(c, "week-04")
    assert "last week's words" not in page
    assert _notes(page) == [""] * 12


def test_a_board_that_already_has_rows_is_not_overwritten(client):
    """Seeding is for an empty board. Anything else would silently replace
    work already done."""
    c, db = client
    with Storage(db) as s:
        s.save_power_rankings("disco", SEASON, "week-03",
                              [{"roster_id": rid, "rank": rid, "tier": 1,
                                "note": ""} for rid in range(1, 13)])
        s.save_power_rankings("disco", SEASON, "week-04",
                              [{"roster_id": 1, "rank": 12, "tier": 4,
                                "note": "mine"}])
    page = _rankings(c, "week-04")
    assert "Nothing saved for week-04 yet" not in page
    assert "12" in _values(page, "rank")
    assert "mine" in page


def test_nothing_is_saved_by_looking_at_the_screen(client):
    """The seeded values are a starting point in a form, not a write."""
    c, db = client
    with Storage(db) as s:
        s.save_power_rankings("disco", SEASON, "week-03",
                              [{"roster_id": rid, "rank": rid, "tier": 1,
                                "note": ""} for rid in range(1, 13)])
    _rankings(c, "week-04")
    with Storage(db) as s:
        assert s.get_power_rankings("disco", SEASON, "week-04") == []


def test_the_preseason_board_has_nothing_to_seed_from(client):
    c, _ = client
    assert "Nothing saved for preseason yet" not in _rankings(c, "preseason")


# ------------------------------------------------------------ bulk approve

def test_no_approval_control_survives_in_the_editing_script(client):
    """Approve, Unapprove and Approve-all-ready are gone. The script that
    both the Room and the editor load carries none of them, so no button
    anywhere can call one."""
    import pathlib

    js = pathlib.Path("static/desk-editor.js").read_text(encoding="utf-8")
    for gone in ("approveAllReady", "collapseApproved", "function approve(",
                 '"/approve"', "approve-chip"):
        assert gone not in js, gone



def test_no_template_renders_an_approve_button(client):
    import pathlib

    for path in pathlib.Path("templates/desk").glob("*.html"):
        html = path.read_text(encoding="utf-8")
        for gone in ("approveAllReady(", "collapseApproved(", "onclick=\"approve(",
                     "Approve all ready", ">Approve section<", ">Unapprove<"):
            assert gone not in html, (path.name, gone)



def test_publish_anyway_is_one_consolidated_warning(client):
    """One list of what may be unread, on the publish screens, with Return
    to issue and Publish anyway. Never one modal per section."""
    import pathlib

    panel = pathlib.Path("templates/desk/_review_panel.html").read_text(encoding="utf-8")
    assert "Unreviewed content" in panel and "Return to issue" in panel
    assert "confirm(" not in panel          # no per-section prompt
    for name in ("publish_confirm.html", "issue_room.html"):
        page = pathlib.Path("templates/desk", name).read_text(encoding="utf-8")
        assert 'include "desk/_review_panel.html"' in page, name
        assert "Publish anyway" in page, name



def test_the_per_section_gate_still_refuses_an_empty_section(client, tmp_path):
    """Whatever the bulk button does, this is the check it goes through."""
    c, _ = client
    r = c.post(f"/commissioner/disco/{SEASON}/issue/week-04/edit/approve",
               json={"section": "lowdown", "action": "approve"})
    assert r.status_code == 400
    assert "empty" in r.json()["error"]
