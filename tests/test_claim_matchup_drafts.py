"""A draft on disk claims a matchup_state row under its own slug.

A row is minted when the packet builds or a preview is approved. A draft
written under a slug before either happened has no row, so the next rename
computes a new slug and the Desk opens an empty file beside his words:
every Surfeit week-2 draft on the live machine, until the claim script.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from leaguepage.config import get_league
from leaguepage.storage import Storage

from fixtures import populate_league, populate_matchups

SEASON = "2027"
LG = get_league("surfeit")


@pytest.fixture
def claim(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location(
        "claim_matchup_drafts",
        Path(__file__).resolve().parent.parent / "scripts" / "claim_matchup_drafts.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["claim_matchup_drafts"] = mod
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "EDITORIAL_DIR", tmp_path / "editorial")
    return mod


def test_a_draft_on_disk_claims_a_row_under_its_own_slug(claim, tmp_path):
    db = tmp_path / "t.sqlite3"
    root = tmp_path / "editorial" / SEASON / LG.slug / "week-01" / "matchups"
    for slug in ("team-1-vs-team-2",          # today's spelling
                 "roster-3-vs-old-name",      # one side still resolves
                 "roster-5-vs-roster-6",      # the row exists under a slug with no draft
                 "nobody-vs-nothing"):        # an orphan
        (root / slug).mkdir(parents=True)
        (root / slug / "draft.md").write_text("Words.\n", encoding="utf-8")
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        populate_matchups(s, LG, week=1, teams=10)
        s.set_matchup_state(league_slug=LG.slug, season=SEASON, week=1, roster_ids=(5, 6),
                            slug="team-5-vs-team-6", selected_angle_id="team-5-vs-team-6:wildcard")
        rows, orphans = claim.plan_claims(s)
        assert [(r["action"], r["roster_lo"], r["roster_hi"], r["slug"]) for r in rows] == [
            ("mint", 3, 4, "roster-3-vs-old-name"),
            ("reslug", 5, 6, "roster-5-vs-roster-6"),
            ("mint", 1, 2, "team-1-vs-team-2")]
        assert [o[3] for o in orphans] == ["nobody-vs-nothing"]
        claim.apply_claims(s, rows)
        states = s.list_matchup_states(LG.slug, SEASON, 1)
        by_pair = {(v["roster_lo"], v["roster_hi"]): v for v in states.values()}
        assert by_pair[(1, 2)]["slug"] == "team-1-vs-team-2"
        assert by_pair[(3, 4)]["slug"] == "roster-3-vs-old-name"
        assert by_pair[(5, 6)]["slug"] == "roster-5-vs-roster-6"
        assert by_pair[(5, 6)]["selected_angle_id"] == "roster-5-vs-roster-6:wildcard"
        assert claim.plan_claims(s) == ([], orphans), "claimed once, planned never again"


def test_a_slug_keyed_table_from_before_the_re_key_is_refused_with_the_remedy(tmp_path):
    """The rename-on-open that carried the old table across is gone with
    the table. A database from before 2026-09-24 is named, not migrated
    in silence and not opened as if nothing were wrong."""
    import sqlite3

    db = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE matchup_state (
            league_slug TEXT NOT NULL, season TEXT NOT NULL, week INTEGER NOT NULL,
            matchup_slug TEXT NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY (league_slug, season, week, matchup_slug));""")
    conn.commit()
    conn.close()
    with pytest.raises(RuntimeError, match="1be934b"):
        Storage(db)
