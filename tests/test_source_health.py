"""What the paper is standing on, and what publication remembers about it.

Three staleness thresholds lived in three modules and no surface showed
them together, which is how this repo was found running a five-day-old
Sleeper sync, a players dictionary almost seven times past its window and a
reference board a month past its own -- with a week being written off all
three.

And publication froze the prose and a timestamp and nothing else. The
matchup table is deleted and re-inserted on every sync, rosters and players
keep one row each, and the Disco week-2 board was overwritten four and a
half hours after that issue shipped. Every week that published without a
record of its inputs lost them permanently.
"""
from __future__ import annotations

import json

import pytest

import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
from leaguepage import source_health as sh
from leaguepage.config import get_league
from leaguepage.publish import publish_assembled_issue
from leaguepage.storage import Storage, utcnow_iso

from fixtures import approve, populate_league, populate_matchups

SEASON = "2027"
LG = get_league("surfeit")


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(ib, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(mp, "EDITORIAL_DIR", tmp_path / "editorial")
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        populate_matchups(s, LG, week=1, teams=10,
                          scores={rid: 90.0 + rid for rid in range(1, 11)})
        s.set_meta("current_week", "1")
    return db, tmp_path


def _hours_ago(h: float) -> str:
    import datetime as dt

    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=h)).isoformat()


# ------------------------------------------------------------------ states

def test_a_fresh_sync_is_current(env):
    db, _tmp = env
    with Storage(db) as s:
        s.set_meta("last_sync_at", _hours_ago(2))
        s.set_meta("players_updated_at", _hours_ago(2))
        rows = {r["key"]: r for r in sh.sleeper_rows(s, LG, SEASON, 1)}
    assert rows["sleeper"]["state"] == sh.CURRENT
    assert rows["players"]["state"] == sh.CURRENT
    assert rows["sleeper"]["action"] == "", "nothing to do about a fresh sync"


def test_a_stale_sync_says_so_and_says_what_to_do(env):
    """The live state when this was written: 5.8 days."""
    db, _tmp = env
    with Storage(db) as s:
        s.set_meta("last_sync_at", _hours_ago(140))
        rows = {r["key"]: r for r in sh.sleeper_rows(s, LG, SEASON, 1)}
    assert rows["sleeper"]["state"] == sh.STALE
    assert rows["sleeper"]["action"] == "Sync now"
    assert "5.8d ago" == rows["sleeper"]["ago"]
    assert str(sh.SYNC_STALE_HOURS) in rows["sleeper"]["detail"]


def test_a_source_that_was_never_synced_is_unavailable(env):
    db, _tmp = env
    with Storage(db) as s:
        rows = {r["key"]: r for r in sh.sleeper_rows(s, LG, SEASON, 1)}
    assert rows["sleeper"]["state"] == sh.UNAVAILABLE
    assert rows["sleeper"]["ago"] == "unknown"


def test_a_missing_optional_source_does_not_block_anything(env):
    """Fantasy Bot and the DFS Lab are optional by design: the week drafts
    without them and the briefs say UNAVAILABLE. An absent optional source
    must not make the paper look broken."""
    db, _tmp = env
    with Storage(db) as s:
        s.set_meta("last_sync_at", _hours_ago(1))
        s.set_meta("players_updated_at", _hours_ago(1))
        rep = sh.report(s, LG, SEASON, 1)
    optional = [r for r in rep["rows"] if r["key"] in ("fantasy_bot", "dfs_lab")]
    assert optional and all(r["state"] == sh.UNAVAILABLE for r in optional)
    assert not any(r["key"] in ("fantasy_bot", "dfs_lab") for r in rep["needs_action"]), \
        "an optional source nobody imported is not an action item"
    assert optional[0]["action"] == "Import this week", "and not 'Re-import'"


def test_a_broken_source_is_a_row_not_a_crash(env, monkeypatch):
    """The Desk home must load even when a reference board is unreadable."""
    import leaguepage.adp as adp_mod

    def boom(*a, **k):
        raise ValueError("board is not JSON")

    monkeypatch.setattr(adp_mod, "load_adp_for_league", boom)
    row = sh.reference_row(LG)
    assert row["state"] == sh.ERROR
    assert "not JSON" in row["detail"]


def test_the_worst_state_summarises_the_table(env):
    db, _tmp = env
    with Storage(db) as s:
        s.set_meta("last_sync_at", _hours_ago(1))
        s.set_meta("players_updated_at", _hours_ago(1))
        fresh = sh.report(s, LG, SEASON, 1)["worst"]
        s.set_meta("last_sync_at", _hours_ago(200))
        stale = sh.report(s, LG, SEASON, 1)["worst"]
    assert stale == sh.STALE
    assert fresh in (sh.CURRENT, sh.STALE, sh.UNAVAILABLE)


# ------------------------------------------------- what publication freezes

def _publish(db, tmp_path):
    with Storage(db) as s:
        for key in ("hardware", "ctp", "power", "tracks", "fades", "forceflow",
                    "blackbox", "false-assumptions", "branches", "draft-capsules"):
            s.set_issue_module(league_slug=LG.slug, season=SEASON,
                               issue_key="week-01", module_key=key, included=0)
        ldir = tmp_path / "editorial" / SEASON / LG.slug / "week-01" / "lowdown"
        ldir.mkdir(parents=True, exist_ok=True)
        (ldir / "lowdown.md").write_text("# The Lowdown\n\nWords.", encoding="utf-8")
        approve(s, league_slug=LG.slug, season=SEASON, issue_key="week-01",
                module_key="lowdown", base_dir=tmp_path / "editorial")
        return publish_assembled_issue(s, LG, SEASON, "week-01", week=1,
                                       published_dir=tmp_path / "published",
                                       base_dir=tmp_path / "editorial")


def test_publication_records_what_was_known_when_it_shipped(env):
    db, tmp = env
    with Storage(db) as s:
        s.set_meta("last_sync_at", _hours_ago(3))
        s.set_meta("players_updated_at", _hours_ago(3))
    snap = json.loads(_publish(db, tmp).read_text(encoding="utf-8"))
    inputs = snap["inputs"]
    assert inputs["recorded_at"]
    keys = {s["key"] for s in inputs["sources"]}
    assert {"sleeper", "players", "reference"} <= keys
    row = next(s for s in inputs["sources"] if s["key"] == "sleeper")
    assert row["state"] and row["as_of"] and row["age_hours"] is not None


def test_the_frozen_record_names_its_inputs_rather_than_copying_them(env):
    """Hashes and timestamps, never the datasets. A snapshot that carried
    the sources would be megabytes per issue against a 21k-character
    corpus, and it is the provenance question that needs answering, not
    the data."""
    db, tmp = env
    path = _publish(db, tmp)
    snap = json.loads(path.read_text(encoding="utf-8"))
    blob = json.dumps(snap["inputs"])
    assert len(blob) < 4000, f"inputs block is {len(blob)} bytes"
    assert "players" not in json.dumps(snap["inputs"]["sync_snapshot"] or {})


def test_the_caveats_are_stated_rather_than_left_implied(env):
    db, tmp = env
    snap = json.loads(_publish(db, tmp).read_text(encoding="utf-8"))
    caveats = " ".join(snap["inputs"]["caveats"])
    assert "projection" in caveats.lower()
    assert "median" in caveats.lower()


def test_publishing_pins_the_inbox_baseline(env):
    """`mark_sync_reviewed` has existed since the inbox shipped and was
    wired to a button nobody pressed: reviewed_at was NULL on every row in
    the live database, so the week-2 queue diffed against week 1. Shipping
    the issue is the statement that the week was handled."""
    db, tmp = env
    with Storage(db) as s:
        s.record_sync_snapshot(league_slug=LG.slug, season=SEASON, week=1,
                               payload={"week": 1})
        before = s.latest_sync_snapshot(LG.slug, SEASON)
        assert before["reviewed_at"] is None
    _publish(db, tmp)
    with Storage(db) as s:
        after = s.latest_sync_snapshot(LG.slug, SEASON)
    assert after["reviewed_at"], "publication did not pin a baseline"


def test_a_failed_publication_pins_nothing(env):
    """Telling the inbox a week was handled when nothing shipped is worse
    than not pinning at all."""
    db, tmp = env
    with Storage(db) as s:
        s.record_sync_snapshot(league_slug=LG.slug, season=SEASON, week=1,
                               payload={"week": 1})
        with pytest.raises(Exception):
            publish_assembled_issue(s, LG, SEASON, "week-99", week=99,
                                    published_dir=tmp / "published",
                                    base_dir=tmp / "editorial")
        assert s.latest_sync_snapshot(LG.slug, SEASON)["reviewed_at"] is None
