"""A Claude draft should be editable text, not text behind a button.

The rule and its three refusals: it fills an empty section, it never
overwrites one he has written, it never approves anything, and it never
lets the page claim he wrote what Claude wrote.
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
from leaguepage import provenance, prose_store
from leaguepage.storage import Storage

from fixtures import populate_league, save_section

SEASON = "2027"
LG = get_league("surfeit")

PROPOSAL = (
    f"<!-- {ROUGH_DRAFT_MARKER} -->\n\n"
    "<b>Tyler Shough, QB (Sealed - Goff'n with the Boys) - New Orleans at Baltimore</b>\n\n"
    "The most useful player in Disco last week was on a bench. Shough\n"
    "scored 23.20\n"
    "for Goff'n with the Boys while Sealed started Jared Goff.\n"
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
    (idir / "sections").mkdir()
    (idir / "proposals").mkdir()
    client = TestClient(create_app(db_path=db))
    return client, db, idir


ROOM = f"/commissioner/surfeit/{SEASON}/issue/draft/room"
EDIT = f"/commissioner/surfeit/{SEASON}/issue/draft/edit"


def _lowdown(idir):
    p = idir / "lowdown" / "lowdown.md"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def test_an_empty_section_opens_with_the_claude_draft_in_it(env):
    client, _db, idir = env
    (idir / "proposals" / "lowdown.md").write_text(PROPOSAL, encoding="utf-8")
    page = client.get(ROOM).text
    assert "The most useful player in Disco last week was on a bench." in page
    # and it is now the section's own text, so the box holds it
    assert _lowdown(idir).strip()


def test_what_lands_in_the_box_is_unwrapped(env):
    client, _db, idir = env
    (idir / "proposals" / "lowdown.md").write_text(PROPOSAL, encoding="utf-8")
    client.get(ROOM)
    assert "Shough scored 23.20 for Goff'n with the Boys" in _lowdown(idir)
    assert "Shough\nscored 23.20" not in _lowdown(idir)


def test_an_opened_draft_is_recorded_as_claudes_and_flagged_unreviewed(env):
    """Provenance does the marker's old job. The draft lands without the
    ROUGH DRAFT scaffolding, so he never has to Accept it just to strip a
    comment, and the record says Claude wrote it; until he edits it the
    publish page lists it as Claude's draft, unedited."""
    from leaguepage.review import review_signals

    client, db, idir = env
    (idir / "proposals" / "lowdown.md").write_text(PROPOSAL, encoding="utf-8")
    client.get(ROOM)
    assert ROUGH_DRAFT_MARKER not in _lowdown(idir)
    with Storage(db) as s:
        row = s.get_prose_provenance("surfeit", SEASON, "draft", "lowdown")
        signals = review_signals(s, LG, SEASON, "draft",
                                 base_dir=idir.parent.parent.parent)
    assert provenance.origin_of(row) == "ai"
    flagged = {i["module_key"]: [r["text"] for r in i["reasons"]]
               for i in signals["items"]}
    assert "Claude's draft, unedited" in flagged.get("lowdown", [])



def test_commissioner_text_is_never_overwritten(env):
    client, _db, idir = env
    mine = "My own opening, written first."
    save_section(client, EDIT, "lowdown", mine)
    (idir / "proposals" / "lowdown.md").write_text(PROPOSAL, encoding="utf-8")
    client.get(ROOM)
    assert _lowdown(idir) == mine
    # the proposal is still offered for comparison rather than applied
    assert "The most useful player in Disco" in client.get(ROOM).text


def test_nothing_is_approved_by_opening_it(env):
    client, db, idir = env
    (idir / "proposals" / "lowdown.md").write_text(PROPOSAL, encoding="utf-8")
    client.get(ROOM)
    with Storage(db) as s:
        rows = s.get_issue_modules("surfeit", SEASON, "draft")
    assert not (rows.get("lowdown") or {}).get("approved")


def test_saving_it_records_claude_as_the_origin_not_the_commissioner(env):
    """The reason the marker stays. A section carrying it is what makes the
    first save record claude-code rather than a commissioner row."""
    client, db, idir = env
    (idir / "proposals" / "lowdown.md").write_text(PROPOSAL, encoding="utf-8")
    client.get(ROOM)
    stored = _lowdown(idir)
    save_section(client, EDIT, "lowdown", stored + "\n\nAnd a line of mine.\n")
    with Storage(db) as s:
        row = s.get_prose_provenance("surfeit", SEASON, "draft", "lowdown")
    assert row, "an origin must be recorded"
    assert provenance.origin_of(row) != "commissioner"


def test_it_is_idempotent_across_reloads(env):
    client, _db, idir = env
    (idir / "proposals" / "lowdown.md").write_text(PROPOSAL, encoding="utf-8")
    client.get(ROOM)
    once = _lowdown(idir)
    client.get(ROOM)
    client.get(ROOM)
    assert _lowdown(idir) == once


def test_no_proposal_means_the_section_stays_empty(env):
    client, _db, idir = env
    client.get(ROOM)
    assert _lowdown(idir) == ""
