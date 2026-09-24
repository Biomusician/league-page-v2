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
import pathlib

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
    with Storage(db) as s:
        # a real snapshot, so `sync_snapshot` is not None and the assertion
        # below has something to be true of. It was running against the
        # literal string "{}" before a fresh critic pointed that out.
        s.record_sync_snapshot(league_slug=LG.slug, season=SEASON, week=1,
                               payload={"week": 1, "standings": {"1": 1, "2": 2},
                                        "results": {"1:1": [1, 100.0, 2, 90.0]}})
    path = _publish(db, tmp)
    snap = json.loads(path.read_text(encoding="utf-8"))
    blob = json.dumps(snap["inputs"])
    assert len(blob) < 4000, f"inputs block is {len(blob)} bytes"
    frozen = snap["inputs"]["sync_snapshot"]
    assert frozen and frozen["payload_hash"], "the snapshot is named by its hash"
    assert set(frozen) == {"taken_at", "payload_hash", "week"},         "a hash and a timestamp, never the payload"
    assert "standings" not in json.dumps(frozen)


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


def test_publishing_an_old_week_does_not_claim_the_newer_ones_were_seen(env):
    """The bug a fresh critic found, and the reason the pin takes a week.

    `mark_sync_reviewed(league, season)` marks the NEWEST snapshot in the
    season. So shipping a late week-2 issue after weeks 3 and 4 had synced
    told the inbox that everything up to week 4 had been reviewed -- and
    the next sync would then diff against week 4, taking week 3's changes
    out of the queue without him ever reading one.
    """
    db, tmp = env
    with Storage(db) as s:
        for wk in (1, 2, 3, 4):
            s.record_sync_snapshot(league_slug=LG.slug, season=SEASON, week=wk,
                                   payload={"week": wk, "n": wk})
    _publish(db, tmp)                       # publishes week-01
    with Storage(db) as s:
        rows = s.list_sync_snapshots(LG.slug, SEASON, limit=10)
    reviewed = sorted(r["week"] for r in rows if r["reviewed_at"])
    assert reviewed == [1], f"weeks marked reviewed: {reviewed}"


def test_the_pin_falls_back_to_the_newest_snapshot_at_or_before_the_week(env):
    """There need not be a snapshot for exactly the week being published."""
    db, tmp = env
    with Storage(db) as s:
        s.record_sync_snapshot(league_slug=LG.slug, season=SEASON, week=1,
                               payload={"week": 1})
        s.record_sync_snapshot(league_slug=LG.slug, season=SEASON, week=5,
                               payload={"week": 5})
        stamped = s.mark_sync_reviewed(LG.slug, SEASON, through_week=3)
        rows = s.list_sync_snapshots(LG.slug, SEASON, limit=10)
    assert stamped
    assert sorted(r["week"] for r in rows if r["reviewed_at"]) == [1]


def test_marking_reviewed_by_hand_still_pins_the_current_state(env):
    """The button is him looking at the current state and saying he is done
    with it, so it passes no week and keeps the old behaviour."""
    db, _tmp = env
    with Storage(db) as s:
        for wk in (1, 2, 3):
            s.record_sync_snapshot(league_slug=LG.slug, season=SEASON, week=wk,
                                   payload={"week": wk})
        s.mark_sync_reviewed(LG.slug, SEASON)
        rows = s.list_sync_snapshots(LG.slug, SEASON, limit=10)
    assert sorted(r["week"] for r in rows if r["reviewed_at"]) == [3]


def test_a_correction_records_the_world_it_was_corrected_in(env):
    """A revision is new prose written later, and it is the file the public
    site renders. Copying the original's inputs forward would have it claim
    a sync that may be weeks old."""
    from leaguepage.publish import revise_issue

    db, tmp = env
    with Storage(db) as s:
        s.set_meta("last_sync_at", _hours_ago(2))
        s.set_meta("players_updated_at", _hours_ago(2))
    original_path = _publish(db, tmp)
    original = json.loads(original_path.read_text(encoding="utf-8"))

    # the world moves on
    with Storage(db) as s:
        s.set_meta("last_sync_at", _hours_ago(500))
        s.set_meta("players_updated_at", _hours_ago(500))
        ldir = tmp / "editorial" / SEASON / LG.slug / "week-01" / "lowdown"
        (ldir / "lowdown.md").write_text("# The Lowdown\n\nCorrected words.",
                                         encoding="utf-8")
        approve(s, league_slug=LG.slug, season=SEASON, issue_key="week-01",
                module_key="lowdown", base_dir=tmp / "editorial")
        r2 = revise_issue(s, LG, SEASON, "week-01", note="fixed a number",
                          week=1, published_dir=tmp / "published",
                          base_dir=tmp / "editorial")
    rev = json.loads(pathlib.Path(r2).read_text(encoding="utf-8"))

    a = next(x for x in original["inputs"]["sources"] if x["key"] == "sleeper")
    b = next(x for x in rev["inputs"]["sources"] if x["key"] == "sleeper")
    assert b["age_hours"] > a["age_hours"] + 100, "the revision re-derived its inputs"
    assert b["state"] != a["state"], "and the verdict moved with them"
    assert rev["corrects_inputs_of"] == original["published_at"]

    # and the original is untouched on disk
    assert json.loads(original_path.read_text(encoding="utf-8")) == original


def test_the_reference_board_is_frozen_with_a_hash_that_resolves(env):
    """A hash is only worth recording if a later reader can get back to the
    bytes. refdata/ is git-tracked, so this one can."""
    db, tmp = env
    snap = json.loads(_publish(db, tmp).read_text(encoding="utf-8"))
    ref = next(s for s in snap["inputs"]["sources"] if s["key"] == "reference")
    if ref["state"] == sh.UNAVAILABLE:
        pytest.skip("no reference board configured for this fixture league")
    assert ref["sha256"], "a git-tracked source file should carry a digest"


def test_one_staleness_threshold_not_two(env):
    """It was defined in two modules, and a threshold that exists twice can
    disagree with itself: the Desk home saying fresh beside a source table
    saying stale."""
    from leaguepage import mission_control

    assert mission_control.SYNC_STALE_HOURS is sh.SYNC_STALE_HOURS
