"""Excluding a section changes issue membership and nothing else.

He reported that after "Exclude from this week's issue" the box came back
showing the old, hard-wrapped text he had just repaired. Exclusion writes
only `issue_modules.included`, so the prose cannot literally be reverted;
what could come back is the card re-rendering from the Claude proposal
rather than from what he saved.

So these pin both halves: the text survives the round trip, and the text
that reaches the box is canonical whichever path it arrives by.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import leaguepage.config as cfg
import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
from leaguepage.config import get_league
from leaguepage.desk import create_app
from leaguepage.matchup_packet import ROUGH_DRAFT_MARKER
from leaguepage.storage import Storage

from fixtures import populate_league, save_section

SEASON = "2027"
LG = get_league("surfeit")

WRAPPED_PROPOSAL = (
    f"<!-- {ROUGH_DRAFT_MARKER} -->\n\n"
    "<b>Tyler Shough, QB (Sealed) - New Orleans at Baltimore</b>\n\n"
    "The most useful player in Disco last week was on a bench. Shough\n"
    "scored 23.20\n"
    "for Goff'n with the Boys while Sealed started Jared Goff for 15.44 and\n"
    "Justin Herbert for 14.26.\n"
)


@pytest.fixture
def env(tmp_path, monkeypatch):
    ed = tmp_path / "editorial"
    monkeypatch.setattr(ib, "EDITORIAL_DIR", ed)
    monkeypatch.setattr(mp, "EDITORIAL_DIR", ed)
    monkeypatch.setattr(cfg, "PUBLISHED_DIR", tmp_path / "published")
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        s.set_meta("current_week", "1")
    idir = ed / SEASON / LG.slug / "draft"
    (idir / "lowdown").mkdir(parents=True)
    (idir / "lowdown" / "lowdown.md").write_text("# The Lowdown\n\nOriginal.\n",
                                                 encoding="utf-8")
    (idir / "sections").mkdir()
    (idir / "proposals").mkdir()
    client = TestClient(create_app(db_path=db))
    return client, db, idir


EDIT = f"/commissioner/surfeit/{SEASON}/issue/draft/edit"
BUILDER = f"/commissioner/surfeit/{SEASON}/issue/draft/builder"
ROOM = f"/commissioner/surfeit/{SEASON}/issue/draft/room"


def _module(client, key, action):
    return client.post(f"{BUILDER}/module",
                       data={"module_key": key, "action": action},
                       follow_redirects=False)


def _stored(idir, name="lowdown"):
    p = (idir / "lowdown" / "lowdown.md") if name == "lowdown" \
        else (idir / "sections" / f"{name}.md")
    return p.read_text(encoding="utf-8") if p.exists() else ""


def test_edit_save_exclude_include_returns_the_edited_text(env):
    client, _db, idir = env
    mine = "My own words, typed in the box, and kept."
    save_section(client, EDIT, "lowdown", mine)
    assert _stored(idir) == mine

    _module(client, "lowdown", "exclude")
    assert _stored(idir) == mine, "exclusion must not touch prose"

    _module(client, "lowdown", "include")
    assert _stored(idir) == mine, "inclusion must not touch prose"

    page = client.get(ROOM).text
    assert "My own words, typed in the box, and kept." in page


def test_exclude_does_not_revert_to_a_claude_proposal(env):
    """The reported shape: a proposal exists on disk, he replaces the text,
    then excludes. The proposal must not win on the way back."""
    client, _db, idir = env
    (idir / "proposals" / "lowdown.md").write_text(WRAPPED_PROPOSAL,
                                                   encoding="utf-8")
    mine = "I rewrote this entirely and it is one clean line."
    save_section(client, EDIT, "lowdown", mine)

    _module(client, "lowdown", "exclude")
    _module(client, "lowdown", "include")

    assert _stored(idir) == mine
    page = client.get(ROOM).text
    assert mine in page


def test_a_reload_alone_does_not_change_the_text(env):
    client, _db, idir = env
    mine = "Reloaded twice and still mine."
    save_section(client, EDIT, "lowdown", mine)
    client.get(ROOM)
    client.get(ROOM)
    assert _stored(idir) == mine


def test_the_proposal_reaching_the_page_is_unwrapped(env):
    """Whatever surface shows the proposal, it shows it canonical: no
    mid-sentence break for him to repair."""
    client, _db, idir = env
    (idir / "proposals" / "lowdown.md").write_text(WRAPPED_PROPOSAL,
                                                   encoding="utf-8")
    page = client.get(ROOM).text
    assert ("The most useful player in Disco last week was on a bench. "
            "Shough scored 23.20 for Goff&#39;n with the Boys" in page
            or "The most useful player in Disco last week was on a bench. "
               "Shough scored 23.20 for Goff'n with the Boys" in page)
    assert "on a bench. Shough\nscored 23.20" not in page


def test_accepting_a_wrapped_proposal_stores_canonical_prose(env):
    client, _db, idir = env
    (idir / "proposals" / "lowdown.md").write_text(WRAPPED_PROPOSAL,
                                                   encoding="utf-8")
    r = client.post(f"{EDIT}/proposal",
                    json={"section": "lowdown", "action": "accept"})
    assert r.status_code == 200, r.text
    stored = _stored(idir)
    assert "Shough scored 23.20 for Goff'n with the Boys" in stored
    assert "Shough\nscored 23.20" not in stored
    # the draft marker comes off on accept, as it always did
    assert ROUGH_DRAFT_MARKER not in stored
    # and the HTML header is still intact
    assert "<b>Tyler Shough, QB (Sealed) - New Orleans at Baltimore</b>" in stored


def test_accepted_prose_survives_an_exclude_include_round_trip(env):
    client, _db, idir = env
    (idir / "proposals" / "lowdown.md").write_text(WRAPPED_PROPOSAL,
                                                   encoding="utf-8")
    client.post(f"{EDIT}/proposal",
                json={"section": "lowdown", "action": "accept"})
    after_accept = _stored(idir)

    _module(client, "lowdown", "exclude")
    _module(client, "lowdown", "include")

    assert _stored(idir) == after_accept
    assert "Shough\nscored 23.20" not in _stored(idir)
