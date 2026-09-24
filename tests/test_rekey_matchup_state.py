"""Carrying slug-keyed matchup_state rows across to the roster-pair key.

The live table held seven rows for five Surfeit games, because a slug
built from a Sleeper name moved when the manager renamed his team. This
script maps every spelling a game has had to the two rosters that played
it, merges the duplicates, and re-homes a chosen angle under the one slug
the row owns now.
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
LEGACY_DDL = """
CREATE TABLE matchup_state_legacy (
    league_slug TEXT NOT NULL, season TEXT NOT NULL, week INTEGER NOT NULL,
    matchup_slug TEXT NOT NULL, selected_angle_id TEXT, custom_angle TEXT,
    angle_note TEXT, prominence_override TEXT,
    status TEXT NOT NULL DEFAULT 'packet_ready', revision_requests TEXT,
    covered_sha TEXT, updated_at TEXT NOT NULL,
    PRIMARY KEY (league_slug, season, week, matchup_slug)
);"""


@pytest.fixture
def rekey(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location(
        "rekey_matchup_state",
        Path(__file__).resolve().parent.parent / "scripts" / "rekey_matchup_state.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["rekey_matchup_state"] = mod
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "EDITORIAL_DIR", tmp_path / "editorial")
    return mod


def _legacy(s, rows):
    s._conn.executescript(LEGACY_DDL)
    for slug, intent, at in rows:
        cols = ["league_slug", "season", "week", "matchup_slug", "updated_at", *intent]
        vals = [LG.slug, SEASON, 1, slug, at, *intent.values()]
        s._conn.execute(
            f"INSERT INTO matchup_state_legacy ({', '.join(cols)}) "
            f"VALUES ({', '.join('?' * len(cols))})", vals)
    s._conn.commit()


def test_two_spellings_of_one_game_become_one_row_with_one_angle(rekey, tmp_path):
    db = tmp_path / "t.sqlite3"
    draft = tmp_path / "editorial" / SEASON / LG.slug / "week-01" / "matchups" / "team-1-vs-team-2"
    draft.mkdir(parents=True)
    (draft / "draft.md").write_text("Words.\n", encoding="utf-8")
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        populate_matchups(s, LG, week=1, teams=10)
        _legacy(s, [
            # the older spelling, from before roster 1 had a name, carries the angle
            ("roster-1-vs-team-2", {"selected_angle_id": "roster-1-vs-team-2:wildcard",
                                    "angle_note": "older note"}, "2027-09-01T00:00:00"),
            # the newer spelling has the draft on disk and a prominence
            ("team-1-vs-team-2", {"prominence_override": "FEATURE"}, "2027-09-05T00:00:00"),
            ("team-3-vs-team-4", {"covered_sha": "abc"}, "2027-09-05T00:00:00"),
            ("ghost-vs-nobody", {"angle_note": "orphan"}, "2027-09-05T00:00:00"),
        ])
        rows, orphans = rekey.plan(s)
        assert [o["matchup_slug"] for o in orphans] == ["ghost-vs-nobody"]
        merged = next(r for r in rows if (r["roster_lo"], r["roster_hi"]) == (1, 2))
        assert merged["slug"] == "team-1-vs-team-2", "the slug with the draft names the game"
        assert sorted(merged["from"]) == ["roster-1-vs-team-2", "team-1-vs-team-2"]
        assert merged["prominence_override"] == "FEATURE"
        assert merged["angle_note"] == "older note", "an older row fills a gap"
        assert merged["selected_angle_id"] == "team-1-vs-team-2:wildcard", \
            "the chosen angle is re-homed under the slug the row owns"

        rekey.apply(s, rows)
        rekey.apply(s, rows)                       # idempotent
        got = s.list_matchup_states(LG.slug, SEASON, 1)
        assert set(got) == {"1:1:2", "1:3:4"}
        assert got["1:1:2"]["slug"] == "team-1-vs-team-2"
        assert got["1:1:2"]["selected_angle_id"] == "team-1-vs-team-2:wildcard"
        assert got["1:3:4"]["covered_sha"] == "abc"
        # the legacy table is left as the record
        assert s._conn.execute("SELECT count(*) FROM matchup_state_legacy").fetchone()[0] == 4


def test_a_row_whose_angle_already_matches_is_left_alone(rekey, tmp_path):
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        populate_matchups(s, LG, week=1, teams=10)
        _legacy(s, [("team-5-vs-team-6", {"selected_angle_id": "team-5-vs-team-6:service"},
                     "2027-09-05T00:00:00")])
        rows, _ = rekey.plan(s)
        assert rows[0]["selected_angle_id"] == "team-5-vs-team-6:service"


def test_a_draft_on_disk_claims_a_row_under_its_own_slug(rekey, tmp_path):
    """A row is minted when the packet builds or a preview is approved. A
    draft written under a slug before either happened has no row, so the
    next rename computes a new slug and the Desk opens an empty file
    beside his words. Every Surfeit week-2 draft on the live machine."""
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
        rows, orphans = rekey.plan_claims(s)
        assert [(r["action"], r["roster_lo"], r["roster_hi"], r["slug"]) for r in rows] == [
            ("mint", 3, 4, "roster-3-vs-old-name"),
            ("reslug", 5, 6, "roster-5-vs-roster-6"),
            ("mint", 1, 2, "team-1-vs-team-2")]
        assert [o[3] for o in orphans] == ["nobody-vs-nothing"]
        rekey.apply_claims(s, rows)
        states = s.list_matchup_states(LG.slug, SEASON, 1)
        by_pair = {(v["roster_lo"], v["roster_hi"]): v for v in states.values()}
        assert by_pair[(1, 2)]["slug"] == "team-1-vs-team-2"
        assert by_pair[(3, 4)]["slug"] == "roster-3-vs-old-name"
        assert by_pair[(5, 6)]["slug"] == "roster-5-vs-roster-6"
        assert by_pair[(5, 6)]["selected_angle_id"] == "roster-5-vs-roster-6:wildcard"
        assert rekey.plan_claims(s) == ([], orphans), "claimed once, planned never again"
