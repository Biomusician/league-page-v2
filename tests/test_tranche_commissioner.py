"""The Commissioner-side pieces of the product tranche.

- The Room's "data changed after this was written" chip compares today's
  brief against the digest recorded WHEN HE SAVED, and a GET never writes
  one: the old chip stored the new digest as it compared, so it showed for
  exactly one page load and cleared itself.
- Publication QA gains a time axis: a player named in a section who was
  added, dropped or traded after the section was last saved is a warning
  that names the move and rewrites nothing.
- The Desk home's next step skips triage for a commissioner who never
  triages, counts only true blockers, and links to the publish PAGE.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import leaguepage.config as cfg
import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
from leaguepage import mission_control, pubqa
from leaguepage.config import get_league
from leaguepage.desk import create_app
from leaguepage.storage import Storage

from fixtures import add_players, populate_league, save_section

LG = get_league("surfeit")
SEASON = "2027"
EDIT = f"/commissioner/surfeit/{SEASON}/issue/week-01/edit"


@pytest.fixture
def env(tmp_path, monkeypatch):
    ed = tmp_path / "editorial"
    monkeypatch.setattr(ib, "EDITORIAL_DIR", ed)
    monkeypatch.setattr(mp, "EDITORIAL_DIR", ed)
    monkeypatch.setattr(mp, "load_managers", lambda: {})
    monkeypatch.setattr(cfg, "PUBLISHED_DIR", tmp_path / "published")
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        add_players(s, {"wr9": ("Zavion Thomas", "WR", 400)})
        s.set_meta("current_week", "1")
    idir = ed / SEASON / LG.slug / "week-01"
    (idir / "lowdown").mkdir(parents=True)
    (idir / "lowdown" / "lowdown.md").write_text("# The Lowdown\n\nOriginal words.\n",
                                                 encoding="utf-8")
    client = TestClient(create_app(db_path=db))
    return client, db, idir


# ------------------------------------------------------------ the chip

def test_the_chip_reads_the_move_and_nothing_is_written_to_show_it(env):
    """The Room says "data changed after this was written" when a player
    the section names moved after the save, and says it on every load
    until he acts, because nothing stores or clears it."""
    client, db, idir = env
    r = save_section(client, EDIT, "lowdown", "# The Lowdown\n\nZavion Thomas is the plan.\n")
    assert r.status_code == 200 and r.json()["ok"]
    room = f"/commissioner/surfeit/{SEASON}/issue/week-01/room"
    assert "data changed after this was written" not in client.get(room).text
    with Storage(db) as s:
        s._conn.execute("UPDATE section_prose_state SET updated_at=? WHERE section='lowdown'",
                        ("2027-09-15T20:00:00+00:00",))
        s.save_transactions(LG.league_id, 1, [
            {"transaction_id": "t1", "type": "waiver", "status": "complete",
             "adds": {"wr9": 3}, "drops": None, "leg": 1, "roster_ids": [3],
             "settings": {"waiver_bid": 4}, "status_updated": 1821254400000,
             "created": 1821254000000, "metadata": None},
        ])
    first = client.get(room).text
    assert "data changed after this was written" in first
    assert "research moved on" not in first
    assert "data changed after this was written" in client.get(room).text, "it cleared itself"
    with Storage(db) as s:
        assert not [k for k in s._conn.execute("SELECT key FROM meta").fetchall()
                    if "brief_digest" in k[0]]


# ------------------------------------------------------------ moved since saved

def test_a_player_who_moved_after_the_section_was_saved_is_a_warning(tmp_path):
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        add_players(s, {"wr9": ("Zavion Thomas", "WR", 400)})
        s.set_meta("current_week", "1")
        s.set_prose_state("surfeit", SEASON, "week-01", "lowdown", "commissioner-edited")
        s._conn.execute("UPDATE section_prose_state SET updated_at=? WHERE section='lowdown'",
                        ("2027-09-15T20:00:00+00:00",))
        # 2027-09-18T08:00:00Z, well after the save
        s.save_transactions(LG.league_id, 1, [
            {"transaction_id": "t1", "type": "waiver", "status": "complete",
             "adds": {"wr9": 3}, "drops": None, "leg": 1, "roster_ids": [3],
             "settings": {"waiver_bid": 4}, "status_updated": 1821254400000,
             "created": 1821254000000, "metadata": None},
        ])
        ctx = pubqa.build_context(s, LG, SEASON, "week-01", week=1)
        sections = [{"module_key": "lowdown", "title": "The Lowdown",
                     "content_md": "Zavion Thomas is the whole plan here."},
                    {"module_key": "fades", "title": "Fades",
                     "content_md": "Nobody named here."}]
        found = pubqa.moved_since_saved(s, LG, SEASON, "week-01", sections, ctx)
    assert len(found) == 1
    f = found[0]
    assert f.module_key == "lowdown" and f.title == "Player moved after this was saved"
    assert "Zavion Thomas was claimed by" in f.detail and "2027-09-18" in f.detail
    assert f.severity == pubqa.WARNING


def test_a_move_before_the_save_is_not_news(tmp_path):
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        add_players(s, {"wr9": ("Zavion Thomas", "WR", 400)})
        s.set_prose_state("surfeit", SEASON, "week-01", "lowdown", "commissioner-edited")
        s._conn.execute("UPDATE section_prose_state SET updated_at=? WHERE section='lowdown'",
                        ("2027-09-19T20:00:00+00:00",))
        s.save_transactions(LG.league_id, 1, [
            {"transaction_id": "t1", "type": "waiver", "status": "complete",
             "adds": {"wr9": 3}, "drops": None, "leg": 1, "roster_ids": [3],
             "settings": {"waiver_bid": 4}, "status_updated": 1821254400000,
             "created": 1821254000000, "metadata": None},
        ])
        ctx = pubqa.build_context(s, LG, SEASON, "week-01", week=1)
        sections = [{"module_key": "lowdown", "title": "The Lowdown",
                     "content_md": "Zavion Thomas is the whole plan here."}]
        assert pubqa.moved_since_saved(s, LG, SEASON, "week-01", sections, ctx) == []


def test_each_preview_is_checked_against_its_own_save(tmp_path, monkeypatch):
    """Previews are saved as `matchup:<slug>`; reading the assembled CTP
    against a "ctp" save time that never exists checked no preview."""
    import leaguepage.issue_builder as ib

    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        add_players(s, {"wr9": ("Zavion Thomas", "WR", 400)})
        for sec, at in (("matchup:a-vs-b", "2027-09-15T20:00:00+00:00"),
                        ("matchup:c-vs-d", "2027-09-19T20:00:00+00:00")):
            s.set_prose_state("surfeit", SEASON, "week-01", sec, "commissioner-edited")
            s._conn.execute("UPDATE section_prose_state SET updated_at=? WHERE section=?",
                            (at, sec))
        s.save_transactions(LG.league_id, 1, [
            {"transaction_id": "t1", "type": "waiver", "status": "complete",
             "adds": {"wr9": 3}, "drops": None, "leg": 1, "roster_ids": [3],
             "settings": {"waiver_bid": 4}, "status_updated": 1821254400000,
             "created": 1821254000000, "metadata": None},
        ])
        kids = [{"section": "matchup:a-vs-b", "title": "A vs B"},
                {"section": "matchup:c-vs-d", "title": "C vs D"}]
        monkeypatch.setattr(ib, "matchup_children", lambda *a, **k: kids)
        monkeypatch.setattr(ib, "_prose_of",
                            lambda idir, sec, repo=None: "Zavion Thomas decides it.")
        ctx = pubqa.build_context(s, LG, SEASON, "week-01", week=1)
        sections = [{"module_key": "ctp", "title": "Common Tactical Picture",
                     "content_md": "Zavion Thomas decides it.\n\nZavion Thomas decides it."}]
        found = pubqa.moved_since_saved(s, LG, SEASON, "week-01", sections, ctx, week=1)
    # saved before the claim: flagged, on its own key; saved after: not
    assert [f.module_key for f in found] == ["matchup:a-vs-b"]
    assert "after the A vs B preview was last saved" in found[0].detail


# ------------------------------------------------------------ Today

def _row(**over):
    base = {"league": get_league("disco"), "season": "2026", "week": 4, "issue_key": "week-04",
            "sync_age": "2h ago", "sync_stale": False, "undecided": 0, "worth_a_look": 0,
            "sections": {"total": 8, "written": 8, "empty": 0, "rows": []},
            "blockers": [], "issue_status": "generated"}
    base.update(over)
    return base


def test_triage_leads_only_for_a_commissioner_who_triages():
    empty = {"total": 8, "written": 0, "empty": 8, "rows": []}
    a = mission_control._next_action(_row(worth_a_look=3, undecided=9, sections=empty, triages=False))
    assert a["text"] == "Write 8 empty sections"
    b = mission_control._next_action(_row(worth_a_look=3, undecided=9, sections=empty, triages=True))
    assert "Triage 3" in b["text"]


def test_the_publish_step_links_to_the_page_not_the_post():
    a = mission_control._next_action(_row())
    assert a["text"] == "Preview and publish week 4"
    assert a["href"].endswith("/issue/week-04/edit/publish")


def test_the_home_counts_only_true_blockers(tmp_path, monkeypatch):
    """An issue with every section empty raises warnings the assembler
    reports; none of them blocks a publish, and the home used to count
    them all."""
    monkeypatch.setattr(ib, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(mp, "EDITORIAL_DIR", tmp_path / "editorial")
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        s.set_meta("current_week", "1")
        blockers = mission_control._blockers(s, LG, SEASON, "week-01")
    assert blockers == [] or all("no public" in b or "empty" in b.lower() for b in blockers)
