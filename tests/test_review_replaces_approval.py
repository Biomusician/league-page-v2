"""Review replaces approval: the week-2 workflow change, pinned.

Per-section Approve/Unapprove is gone. What guarded against a Claude draft
reaching the page unread is now evidence (`leaguepage/review.py`) shown
once on the publish screens, with Publish anyway beside it. True blockers
(privacy, test content, broken structure, unresolved names, an empty
issue) still refuse. Claude drafts open into empty fields with no clicks,
never over his words, and keep their AI origin whatever happens next.
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

import leaguepage.config as cfg
import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
from leaguepage import provenance
from leaguepage.config import get_league
from leaguepage.desk import create_app
from leaguepage.issue_builder import (
    assemble_issue, ctp_header, ctp_side, matchup_children, power_content_md,
    ranking_board, record_text,
)
from leaguepage.matchup_packet import CTP_CONTRACT, CTP_MAX_PARAGRAPHS, ROUGH_DRAFT_MARKER
from leaguepage.matchup_interest import WORD_TARGETS
from leaguepage.review import looks_like_ranking, review_signals
from leaguepage.storage import Storage

from fixtures import populate_league, populate_matchups, save_section, set_records

SEASON = "2027"
LG = get_league("surfeit")
BASE = f"/commissioner/surfeit/{SEASON}/issue/week-01"
ROOM = f"{BASE}/room"
EDIT = f"{BASE}/edit"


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
    (idir / "lowdown" / "lowdown.md").write_text("# The Lowdown\n\nHis words.\n",
                                                 encoding="utf-8")
    (idir / "sections").mkdir()
    (idir / "proposals").mkdir()
    return TestClient(create_app(db_path=db)), db, idir


def _child(db, i=0):
    with Storage(db) as s:
        return matchup_children(s, LG, SEASON, "week-01", week=1)[i]


def _proposal(idir, section, text):
    name = section.replace(":", "--")
    (idir / "proposals" / f"{name}.md").write_text(
        f"<!-- {ROUGH_DRAFT_MARKER} -->\n\n{text}", encoding="utf-8")


def _preview(idir, slug):
    p = idir / "matchups" / slug / "draft.md"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def _ranking_for(db):
    """A proposal naming every team by its real public name."""
    from leaguepage.team_names import resolve_public_names

    with Storage(db) as s:
        names = {rid: v["name"] for rid, v in resolve_public_names(s, LG).items()}
    lines = ["# Proposed", "", "## Tier 1", ""]
    for i, rid in enumerate(sorted(names), start=1):
        lines += [f"**{i}. {names[rid]}**", f"Claude's note on {names[rid]}.", ""]
    return "\n".join(lines), names


# ------------------------------------------------ 1-3. zero-click, no overwrite

def test_1_a_matchup_proposal_opens_into_its_empty_preview(env):
    client, db, idir = env
    child = _child(db)
    _proposal(idir, child["section"], "One sentence of thesis.\n\nLast week.\n")
    client.get(ROOM)
    text = _preview(idir, child["slug"])
    assert "One sentence of thesis." in text
    assert ROUGH_DRAFT_MARKER not in text          # no Accept needed to strip it
    assert not (idir / "proposals" / f"{child['section'].replace(':', '--')}.md").exists()


def test_2_a_ranking_proposal_fills_the_empty_table(env):
    client, db, idir = env
    text, names = _ranking_for(db)
    (idir / "proposals" / "power.md").write_text(text, encoding="utf-8")
    client.get(ROOM)
    with Storage(db) as s:
        rows = s.get_power_rankings("surfeit", SEASON, "week-01")
        row = s.get_prose_provenance("surfeit", SEASON, "week-01", "power")
    assert sorted(r["rank"] for r in rows) == list(range(1, 11))
    assert all(r["note"].startswith("Claude's note") for r in rows)
    assert provenance.origin_of(row) == "ai"


def test_3_his_words_are_never_overwritten(env):
    client, db, idir = env
    child = _child(db)
    save_section(client, EDIT, child["section"], "Mine, typed first.\n")
    _proposal(idir, child["section"], "Claude's newer idea.\n")
    client.get(ROOM)
    assert _preview(idir, child["slug"]) == "Mine, typed first.\n"
    # the proposal waits beside it instead, and the review list says so
    with Storage(db) as s:
        sig = review_signals(s, LG, SEASON, "week-01", week=1,
                             base_dir=idir.parent.parent.parent)
    reasons = [r["text"] for i in sig["items"] for r in i["reasons"]]
    assert "a Claude proposal is waiting beside it" in reasons


def test_3b_a_saved_ranking_is_never_replaced_by_a_proposal(env):
    client, db, idir = env
    with Storage(db) as s:
        s.save_power_rankings("surfeit", SEASON, "week-01",
                              [{"roster_id": 1, "rank": 1, "tier": 1, "note": "his"}])
    text, _ = _ranking_for(db)
    (idir / "proposals" / "power.md").write_text(text, encoding="utf-8")
    client.get(ROOM)
    with Storage(db) as s:
        rows = s.get_power_rankings("surfeit", SEASON, "week-01")
    assert [r["note"] for r in rows] == ["his"]


def test_3c_untouched_claude_text_may_be_replaced_edited_text_may_not(env):
    client, db, idir = env
    child = _child(db)
    _proposal(idir, child["section"], "First Claude draft.\n")
    client.get(ROOM)
    _proposal(idir, child["section"], "Second Claude draft.\n")
    client.get(ROOM)
    assert "Second Claude draft." in _preview(idir, child["slug"])
    # one edited character and the field is his
    save_section(client, EDIT, child["section"], "Second Claude draft!\n")
    _proposal(idir, child["section"], "Third Claude draft.\n")
    client.get(ROOM)
    assert _preview(idir, child["slug"]) == "Second Claude draft!\n"


# --------------------------------------------------- 4. AI origin survives

def test_4_ai_origin_survives_his_edit_and_publication(env):
    from leaguepage import publish as pub

    client, db, idir = env
    child = _child(db)
    _proposal(idir, child["section"], "Claude wrote this.\n")
    client.get(ROOM)
    save_section(client, EDIT, child["section"], "Claude wrote this. He sharpened it.\n")
    with Storage(db) as s:
        row = s.get_prose_provenance("surfeit", SEASON, "week-01", child["section"])
        state = provenance.state_for(s, league_slug="surfeit", season=SEASON,
                                     issue_key="week-01", section=child["section"],
                                     text=_preview(idir, child["slug"]))
        out = pub.publish_assembled_issue(s, LG, SEASON, "week-01", week=1,
                                          published_dir=idir.parent.parent.parent.parent / "published")
        after = s.get_prose_provenance("surfeit", SEASON, "week-01", child["section"])
    assert provenance.origin_of(row) == "ai"
    assert state["label"] == provenance.LABEL_AI_EDITED
    assert provenance.origin_of(after) == "ai"          # publishing never converts it
    assert provenance.LABEL_AI_EDITED in out.read_text(encoding="utf-8")


# --------------------------------------------- 5-8. no approval, one warning

def test_5_no_approve_or_unapprove_control_renders(env):
    client, _db, _idir = env
    for url in (ROOM, EDIT, f"{BASE}/builder", f"{BASE}/lowdown", f"{EDIT}/publish"):
        html = client.get(url).text
        for gone in ("Approve all ready", "Unapprove", ">Approve<", "approve('",
                     "NOT APPROVED", "changed since approval"):
            assert gone not in html, (url, gone)


def test_6_unreviewed_content_warns_and_publish_anyway_is_offered(env):
    client, db, idir = env
    (idir / "proposals" / "hardware.md").write_text("Claude's hardware.\n",
                                                    encoding="utf-8")
    client.get(ROOM)
    page = client.get(f"{EDIT}/publish").text
    assert "Unreviewed content" in page and "Weekly Hardware" in page
    assert "Claude&#39;s draft, unedited" in page or "Claude's draft, unedited" in page
    assert "Publish anyway" in page and "Return to issue" in page
    assert 'action="' + EDIT + '/publish-start"' in page     # the button posts


def test_7_the_warning_is_one_consolidated_list(env):
    client, db, idir = env
    for key in ("hardware", "tracks", "fades"):
        (idir / "proposals" / f"{key}.md").write_text(f"Claude's {key}.\n",
                                                      encoding="utf-8")
    client.get(ROOM)
    page = client.get(f"{EDIT}/publish").text
    assert page.count("Unreviewed content</h3>") == 1
    assert page.count('class="card review-panel"') == 1
    for title in ("Weekly Hardware", "Tracks of Interest", "Fades"):
        assert title in page.split('id="unreviewed"')[1]


def test_8_old_approval_state_never_blocks(env):
    """An approval recorded against text that has since changed was a
    blocker. Now it is history, and the issue publishes."""
    from fixtures import approve

    client, db, idir = env
    with Storage(db) as s:
        approve(s, league_slug="surfeit", season=SEASON, issue_key="week-01",
                module_key="lowdown")
    save_section(client, EDIT, "lowdown", "# The Lowdown\n\nChanged after approval.\n")
    with Storage(db) as s:
        assembled = assemble_issue(s, LG, SEASON, "week-01", week=1, enforce=True)
        rows = s.get_issue_modules("surfeit", SEASON, "week-01")
    assert rows["lowdown"]["approved"]                    # audit history kept
    assert "Changed after approval." in next(
        x for x in assembled["sections"] if x["module_key"] == "lowdown")["content_md"]


# ------------------------------------------------- 9. true blockers remain

def test_9_privacy_still_blocks_and_publish_anyway_is_not_offered(env, monkeypatch):
    import leaguepage.site_build as sb

    monkeypatch.setattr(sb, "_private_handles", lambda names=None: ["zzsecrethandle"])
    client, db, idir = env
    (idir / "lowdown" / "lowdown.md").write_text("zzsecrethandle had a night.\n",
                                                 encoding="utf-8")
    page = client.get(f"{EDIT}/publish").text
    assert "Publish anyway" not in page and "Publish &amp; Deploy" not in page
    drawer = client.get(ROOM).text.split('id="pubdlg"')[1]
    assert "Publishing is refused" in drawer and 'name="confirm_deploy"' not in drawer


def test_9b_test_content_and_broken_structure_still_block(env):
    client, db, idir = env
    (idir / "lowdown" / "lowdown.md").write_text("TEST DRAFT\n", encoding="utf-8")
    with Storage(db) as s, pytest.raises(ValueError, match="TEST DRAFT"):
        assemble_issue(s, LG, SEASON, "week-01", week=1, enforce=True)
    assert "malformed" in ib.BLOCKING_KINDS and "test-marker" in ib.BLOCKING_KINDS
    assert "rough-draft" not in ib.BLOCKING_KINDS


def test_9c_a_rough_draft_marker_no_longer_drops_a_preview(env):
    client, db, idir = env
    child = _child(db)
    d = idir / "matchups" / child["slug"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "draft.md").write_text(f"<!-- {ROUGH_DRAFT_MARKER} -->\nStill Claude's.\n",
                                encoding="utf-8")
    with Storage(db) as s:
        ctp = next(x for x in assemble_issue(s, LG, SEASON, "week-01", week=1)["sections"]
                   if x["module_key"] == "ctp")
    assert "Still Claude's." in ctp["content_md"]
    assert ROUGH_DRAFT_MARKER not in ctp["content_md"]


# --------------------------------------- 10-11. one ranking, rendered once

def test_10_a_peer_edit_updates_the_week_section(env):
    client, db, idir = env
    with Storage(db) as s:
        rids = [r["roster_id"] for r in s.get_rosters(LG.league_id)]
    form = {"label": "week-01", "back": "room"}
    for i, rid in enumerate(rids, start=1):
        form.update({f"rank_{rid}": str(i), f"tier_{rid}": "2", f"note_{rid}": f"n{rid}"})
    r = client.post(f"{EDIT}/rankings", data=form, follow_redirects=False)
    assert r.headers["location"].endswith("/room#power")
    form[f"note_{rids[0]}"] = "Edited in the room."
    client.post(f"{EDIT}/rankings", data=form)
    with Storage(db) as s:
        power = next(x for x in assemble_issue(s, LG, SEASON, "week-01", week=1)["sections"]
                     if x["module_key"] == "power")
    assert "Edited in the room." in power["content_md"]
    assert "Near-Peer Competition" in power["content_md"]


def test_11_the_room_and_the_rankings_page_are_one_board(env):
    client, db, idir = env
    with Storage(db) as s:
        s.save_power_rankings("surfeit", SEASON, "week-01",
                              [{"roster_id": 3, "rank": 1, "tier": 1, "note": "only copy"}])
        board = ranking_board(s, LG, SEASON, "week-01")
    room = client.get(ROOM).text
    page = client.get(f"/commissioner/surfeit/{SEASON}/rankings/week-01").text
    for html in (room, page):
        assert html.count(">\nonly copy</textarea>") == 1
        assert 'name="tier_3"' in html and "1 · Peer Competition" in html
    assert board["teams"][0]["roster_id"] == 3
    # one table: nothing else stores a ranking for the section
    with Storage(db) as s:
        assert len(s.get_power_rankings("surfeit", SEASON, "week-01")) == 1


def test_11b_an_intro_that_is_a_ranking_is_flagged(env):
    assert looks_like_ranking("1. A\n2. B\n**3. C**\n")
    assert not looks_like_ranking("A short intro about the week.")
    content = power_content_md("Intro.", [{"roster_id": 1, "rank": 1, "tier": 2,
                                          "note": "n"}], {1: "Team"})
    assert content.startswith("Intro.") and "1. **Team** · Near-Peer Competition — n" in content


# ------------------------------------------------------ 12. the CTP header

def test_12_header_carries_gm_and_record_left_and_right():
    left = ("Wild SeeKats (Seebass/Kats)", {"wins": 1, "losses": 0})
    right = ("Swanson", {"wins": 0, "losses": 1})
    assert ctp_header(left, right) == "Wild SeeKats (Seebass/Kats; 1-0) vs. Swanson (0-1)"
    assert ctp_header(left, right, odds=(45, 55)).endswith("|| 45:55")
    assert ctp_side("Gary", {"wins": 1, "losses": 0, "ties": 1}) == "Gary (1-0-1)"
    assert record_text(None) == "0-0"


@pytest.mark.parametrize("odds", [(45, 45), (60, 30), (-5, 105)])
def test_12b_odds_must_be_two_shares_of_100(odds):
    with pytest.raises(ValueError):
        ctp_header(("A", {}), ("B", {}), odds=odds)


def test_12c_the_assembled_preview_uses_the_header(env):
    client, db, idir = env
    child = _child(db)
    with Storage(db) as s:
        set_records(s, LG, {r: (1 if r % 2 else 0, 0 if r % 2 else 1, 100.0)
                            for r in range(1, 11)})
    d = idir / "matchups" / child["slug"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "draft.md").write_text("Words.\n", encoding="utf-8")
    with Storage(db) as s:
        ctp = next(x for x in assemble_issue(s, LG, SEASON, "week-01", week=1)["sections"]
                   if x["module_key"] == "ctp")
    heading = next(l for l in ctp["content_md"].splitlines() if l.startswith("### "))
    assert " vs. " in heading and "-" in heading and "||" not in heading   # no invented odds


# ----------------------------------------------------- 13. the CTP contract

def test_13_the_contract_caps_paragraphs_and_fixes_the_opening():
    assert CTP_MAX_PARAGRAPHS == 3
    assert "At most 3 paragraphs" in CTP_CONTRACT
    assert "Exactly one sentence" in CTP_CONTRACT
    assert "No odds" in CTP_CONTRACT and "No heading" in CTP_CONTRACT
    assert "last week's result" in CTP_CONTRACT and "The draft is" in CTP_CONTRACT
    assert '"they"' in CTP_CONTRACT                 # never assume pronouns
    assert WORD_TARGETS["STANDARD"] == "90-130"
    assert WORD_TARGETS["MAJOR"] == "120-170"
    assert WORD_TARGETS["FEATURE"] == "150-220"
    assert "—" not in CTP_CONTRACT                  # the voice rules apply to it too


# ------------------------------------------------ 14. history is untouched

def test_14_a_published_issue_keeps_its_heading_and_is_never_opened_into(env):
    client, db, idir = env
    child = _child(db)
    d = idir / "matchups" / child["slug"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "draft.md").write_text("Shipped words.\n", encoding="utf-8")
    # "Published" is answered by published/, so the simulation is a file
    # there. Writing the issue row alone would simulate the state a publish
    # can no longer produce -- a row claiming a file that does not exist.
    snap = cfg.PUBLISHED_DIR / "surfeit" / SEASON / "week-01.json"
    snap.parent.mkdir(parents=True, exist_ok=True)
    snap.write_text(json.dumps({
        "league": "surfeit", "season": SEASON, "issue_key": "week-01",
        "issue_label": "Week 1", "published_at": "2027-09-10T00:00:00+00:00",
        "sections": [], "matchups": [], "inputs": {}}), encoding="utf-8")
    (idir / "proposals" / "hardware.md").write_text("Late Claude idea.\n",
                                                    encoding="utf-8")
    client.get(ROOM)
    assert not (idir / "sections" / "hardware.md").exists()
    with Storage(db) as s:
        ctp = next(x for x in assemble_issue(s, LG, SEASON, "week-01", week=1)["sections"]
                   if x["module_key"] == "ctp")
    heading = next(l for l in ctp["content_md"].splitlines() if l.startswith("### "))
    assert " vs " in heading and " vs. " not in heading


# ------------------------------------------------- 15. provenance taxonomy

def test_15_the_provenance_taxonomy_is_intact():
    assert provenance.LABELS == (
        "AI-generated", "AI-generated · Commish edited",
        "Automatically generated", "Automatically generated · Commish edited",
        "Commish-written", "Commish-written · AI-assisted")
    import inspect
    assert "approv" not in inspect.getsource(provenance).lower()
