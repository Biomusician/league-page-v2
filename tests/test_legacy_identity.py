"""The identity backfill for the issues published before snapshots froze it.

Two halves. The manifest reader (`leaguepage.legacy_identity`) fills a
snapshot's `teams` and `matchups` in memory from one file bound to each
snapshot's hash, and never touches the file. The backfill script
(`scripts/backfill_legacy_identity.py`) resolves every roster from
evidence that existed at or before the freeze -- overrides confirmed
before it, the packet names of the day, the players a capsule names and
who drafted them, the revision chain, the week's schedule -- and refuses
a file it cannot resolve rather than guessing.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from leaguepage import legacy_identity as li
from leaguepage.config import get_league
from leaguepage.storage import Storage

from fixtures import populate_league, populate_matchups

SEASON = "2027"
LG = get_league("surfeit")
FROZEN = "2027-09-10T12:00:00+00:00"
EARLY, LATE = "2027-09-01T00:00:00+00:00", "2027-09-20T00:00:00+00:00"


def _snapshot(path: Path, issue_key: str, sections: list[dict], **extra) -> dict:
    snap = {"league": LG.slug, "season": SEASON, "issue_key": issue_key,
            "issue_label": issue_key, "published_at": FROZEN, "sections": sections, **extra}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
    return snap


# --------------------------------------------------------------- reader

def test_the_manifest_fills_only_what_is_absent_and_only_a_matching_file(tmp_path):
    pdir = tmp_path / "published"
    path = pdir / LG.slug / SEASON / "week-01.json"
    snap = _snapshot(path, "week-01", [])
    entry = {"sha256": li.sha256_of(path),
             "teams": [{"roster_id": 1, "public_name": "Old One"}],
             "matchups": [{"heading": "Old One vs Old Two", "roster_ids": [1, 2]}]}
    key = li.entry_key(path, pdir)
    assert key == f"{LG.slug}/{SEASON}/week-01.json"

    filled, note = li.apply(snap, path, {key: entry}, published_dir=pdir)
    assert note is None and filled is not snap, "a copy, never a write"
    assert filled["teams"] == entry["teams"] and filled["matchups"] == entry["matchups"]
    assert filled["identity_source"] == li.MANIFEST_NAME
    assert "teams" not in snap, "the loaded dict is untouched"

    own = dict(snap, teams=[{"roster_id": 1, "public_name": "Its Own"}])
    filled, _ = li.apply(own, path, {key: entry}, published_dir=pdir)
    assert filled["teams"] == own["teams"], "the snapshot's own record wins"
    assert filled["matchups"] == entry["matchups"], "what it lacks is filled"

    # A file that froze both since the manifest was written takes nothing
    # from it, and must not claim it did.
    whole = dict(own, matchups=[{"heading": "Its Own vs Its Two", "roster_ids": [1, 2]}])
    same, note = li.apply(whole, path, {key: entry}, published_dir=pdir)
    assert same is whole and note is None and "identity_source" not in same

    same, note = li.apply(snap, path, {}, published_dir=pdir)
    assert same is snap and note is None

    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    same, note = li.apply(snap, path, {key: entry}, published_dir=pdir)
    assert same is snap and "different version" in note and "backfill_legacy_identity" in note


def test_the_manifest_file_is_versioned_and_optional(tmp_path):
    assert li.load(tmp_path) == {}
    li.manifest_path(tmp_path).write_text(json.dumps({"version": 99, "entries": {}}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="version"):
        li.load(tmp_path)
    li.manifest_path(tmp_path).write_text(
        json.dumps({"version": li.VERSION, "entries": {"a/b.json": {"sha256": "x"}}}), encoding="utf-8")
    assert li.load(tmp_path) == {"a/b.json": {"sha256": "x"}}


def test_the_build_loads_a_legacy_issue_with_its_identity_and_never_rewrites_it(tmp_path):
    from leaguepage import site_build

    pdir = tmp_path / "published"
    path = pdir / LG.slug / SEASON / "week-01.json"
    _snapshot(path, "week-01", [])
    before = path.read_bytes()
    li.manifest_path(pdir).write_text(json.dumps({
        "version": li.VERSION,
        "entries": {li.entry_key(path, pdir): {
            "sha256": li.sha256_of(path),
            "teams": [{"roster_id": 4, "public_name": "Dave"}], "matchups": []}}}),
        encoding="utf-8")
    notes: list[str] = []
    snaps = site_build._load_snapshots(LG, pdir, notes)
    assert snaps[0]["teams"] == [{"roster_id": 4, "public_name": "Dave"}] and notes == []
    assert path.read_bytes() == before


# ------------------------------------------------------------- backfill

@pytest.fixture
def backfill(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location(
        "backfill_legacy_identity",
        Path(__file__).resolve().parent.parent / "scripts" / "backfill_legacy_identity.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["backfill_legacy_identity"] = mod
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "EDITORIAL_DIR", tmp_path / "editorial")
    return mod


@pytest.fixture
def league(tmp_path):
    """Ten rosters named Team N by override, confirmed before the freeze --
    except roster 4, whose override is later than the freeze and whose
    name of the day survives only in a packet."""
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        populate_matchups(s, LG, week=1, teams=10)          # pairs (1,2) (3,4) ... (9,10)
        for rid in range(1, 11):
            s.set_public_team_name(LG.slug, rid, f"Team {rid}")
        s._conn.execute("UPDATE team_names SET confirmed_at=?", (EARLY,))
        s._conn.execute("UPDATE team_names SET confirmed_at=? WHERE roster_id=4", (LATE,))
        s._conn.commit()
    packet = tmp_path / "editorial" / SEASON / LG.slug / "week-01" / "matchups" / "team-3-vs-old-four" / "generated"
    packet.mkdir(parents=True)
    (packet / "data.json").write_text(json.dumps({"matchup": {"teams": [
        {"roster_id": 3, "team_name": "Team 3"}, {"roster_id": 4, "team_name": "Old Four"}]}}),
        encoding="utf-8")
    return db


def _entry(backfill, db, path, siblings=()):
    with Storage(db) as s:
        resolver = backfill.Resolver(s, LG, SEASON)
        return backfill.backfill_file(s, LG, path, resolver, list(siblings))


def test_a_week_issue_is_placed_by_overrides_of_the_day_the_packet_and_the_schedule(backfill, league, tmp_path):
    path = tmp_path / "published" / LG.slug / SEASON / "week-01.json"
    _snapshot(path, "week-01", [{"module_key": "ctp", "title": "CTP", "content_md":
        "### Team 1 (0-0) vs Team 2 (0-0)\n\nA.\n\n### Team 3 vs Old Four\n\nB.\n\n"
        "### Team 5 vs Team 6\n\nC.\n\n### Team 7 vs Team 8\n\nD.\n\n### Team 9 vs Team 10\n\nE.\n"}])
    entry, problems = _entry(backfill, league, path)
    assert problems == [] and entry is not None
    assert [m["roster_ids"] for m in entry["matchups"]] == [[1, 2], [3, 4], [5, 6], [7, 8], [9, 10]]
    assert entry["matchups"][0]["names"] == ["Team 1", "Team 2"], "records stripped, name as written"
    teams = {t["roster_id"]: t for t in entry["teams"]}
    assert len(teams) == 10
    assert teams[4]["public_name"] == "Old Four" and teams[4]["source"] == "issue-text"
    assert "packet" in entry["evidence"]["4"]
    assert teams[1]["source"] == "commissioner" and teams[1]["confirmed_at"] == EARLY
    assert entry["sha256"] == li.sha256_of(path) and entry["frozen_at"] == FROZEN


def test_one_resolved_side_places_a_game_through_the_schedule(backfill, league, tmp_path):
    path = tmp_path / "published" / LG.slug / SEASON / "week-01.json"
    _snapshot(path, "week-01", [{"module_key": "ctp", "title": "CTP", "content_md":
        "### Team 5 vs Somebody Renamed Since\n\nA.\n"}])
    entry, problems = _entry(backfill, league, path)
    assert problems == [] and entry["matchups"][0]["roster_ids"] == [5, 6]
    assert "schedule pairs roster 5 with roster 6" in entry["evidence"]["6"]
    assert {t["roster_id"]: t["public_name"] for t in entry["teams"]}[6] == "Somebody Renamed Since"


def test_a_heading_nothing_can_prove_leaves_the_file_off_the_manifest(backfill, league, tmp_path):
    path = tmp_path / "published" / LG.slug / SEASON / "week-01.json"
    _snapshot(path, "week-01", [{"module_key": "ctp", "title": "CTP", "content_md":
        "### Ghost vs Phantom\n\nA.\n\n### Team 1 vs Team 2\n\nB.\n"}])
    entry, problems = _entry(backfill, league, path)
    assert entry is None and len(problems) == 1 and "neither side" in problems[0]


def test_two_resolved_sides_that_did_not_play_each_other_are_refused(backfill, league, tmp_path):
    path = tmp_path / "published" / LG.slug / SEASON / "week-01.json"
    _snapshot(path, "week-01", [{"module_key": "ctp", "title": "CTP", "content_md":
        "### Team 1 vs Team 3\n\nA.\n"}])
    entry, problems = _entry(backfill, league, path)
    assert entry is None and "did not play" in problems[0]


def test_a_draft_capsule_is_placed_by_the_players_it_names_and_a_revision_by_its_sibling(backfill, league, tmp_path):
    with Storage(league) as s:
        drafts = s.get_drafts_for_league(LG.league_id)
        pick = next(p for p in s.get_draft_picks(drafts[0]["draft_id"]) if p.get("roster_id") == 6)
        player = f"{pick['metadata']['first_name']} {pick['metadata']['last_name']}"
    pdir = tmp_path / "published" / LG.slug / SEASON
    original = _snapshot(pdir / "draft.json", "draft", [{"module_key": "custom", "title": "Draft Power Rankings",
        "content_md": f"## Draft Power Rankings\n\n### 1. Mystery Team (+10)\n\nThey took {player} early.\n\n"
                      "### 2. Team 1 (+5)\n\nFine.\n\n### 3. Nameless (-3)\n\nNothing to see.\n"}])
    revision = _snapshot(pdir / "draft.r2.json", "draft", [{"module_key": "custom", "title": "Draft Power Rankings",
        "content_md": f"## Draft Power Rankings\n\n### 1. Mystery Team (+10)\n\nThey took {player} early.\n\n"
                      "### 2. Team 1 (+5)\n\nFine.\n\n### 3. Team 9 (-3)\n\nNothing to see.\n"}],
        revision=2, revises="draft", revised_at=FROZEN)
    entry, problems = _entry(backfill, league, pdir / "draft.json", siblings=[revision])
    assert problems == [] and entry is not None
    teams = {t["roster_id"]: t["public_name"] for t in entry["teams"]}
    assert teams[6] == "Mystery Team" and f"drafted by roster 6" in entry["evidence"]["6"]
    assert teams[9] == "Nameless" and "revision 2" in entry["evidence"]["9"]
    assert entry["matchups"] == []
    entry2, problems2 = _entry(backfill, league, pdir / "draft.r2.json", siblings=[original])
    assert problems2 == [] and {t["roster_id"]: t["public_name"] for t in entry2["teams"]}[9] == "Team 9"


def test_todays_name_is_never_evidence(backfill, league, tmp_path):
    """Roster 4's override 'Team 4' is confirmed after the freeze. A heading
    that names 'Team 4' is not placed on it by that override; with no
    packet or schedule route either, the file stays off the manifest."""
    path = tmp_path / "published" / LG.slug / SEASON / "draft.json"
    _snapshot(path, "draft", [{"module_key": "custom", "title": "R",
                               "content_md": "## R\n\n### 1. Team 4 (+1)\n\nWords.\n"}])
    entry, problems = _entry(backfill, league, path)
    assert entry is None and "Team 4" in problems[0]
