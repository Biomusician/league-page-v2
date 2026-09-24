"""A publish either becomes a complete valid publication or it does not
become a publication.

Proved by injecting a fault at each boundary and looking at what is left:
the file under published/, the issue row, the inbox baseline pin, and what
the next attempt does with it. The order is the file first, then one
database transaction, so every outcome here is one of two: nothing shipped
and nothing claims it did, or the file shipped and publishing again
finishes the rest without touching the file.

The fault is armed once. The retry in each test is the same call with the
same inputs, which is what a person does after a failed publish.
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

import leaguepage.config as cfg
import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
from leaguepage import publish as pub
from leaguepage import site_build
from leaguepage.config import get_league
from leaguepage.publish import (
    PublishError, is_published, publish_assembled_issue, reconcile_publication,
    revise_issue, snapshot_family, write_snapshot_atomically,
)
from leaguepage.storage import Storage

from fixtures import approve, populate_league, populate_matchups

SEASON = "2027"
LEAGUE = get_league("surfeit")
KEY = "draft"
ORIGINAL = "The room was set, and then it was not. A first draft of history.\n"
CORRECTED = "The room was set, and then it was not. A corrected draft of history.\n"


class Boom(RuntimeError):
    """The injected fault. Its own class so nothing else can be mistaken for it."""


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(ib, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(mp, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(cfg, "PUBLISHED_DIR", tmp_path / "published")
    monkeypatch.setattr(mp, "load_managers", lambda: {})
    monkeypatch.setattr(mp, "load_coalitions",
                        lambda: {"identities": {}, "coalitions": [], "relationships": []})
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LEAGUE, teams=10, rounds=3, picks="complete", season=SEASON)
        s.set_meta("current_week", "1")
        populate_matchups(s, LEAGUE, week=1, teams=10,
                          scores={rid: 90.0 + rid for rid in range(1, 11)})
        # Something for the baseline pin to land on.
        s.record_sync_snapshot(league_slug=LEAGUE.slug, season=SEASON, week=1,
                               payload={"week": 1})
    return db, tmp_path


def _write_lowdown(tmp, text):
    ldir = tmp / "editorial" / SEASON / LEAGUE.slug / KEY / "lowdown"
    ldir.mkdir(parents=True, exist_ok=True)
    (ldir / "lowdown.md").write_text(text, encoding="utf-8")


def _ready(s, tmp):
    for key in ("hardware", "ctp", "power", "tracks", "fades", "forceflow",
                "blackbox", "false-assumptions", "branches", "draft-capsules",
                "custom"):
        s.set_issue_module(league_slug=LEAGUE.slug, season=SEASON,
                           issue_key=KEY, module_key=key, included=0)
    approve(s, league_slug=LEAGUE.slug, season=SEASON, issue_key=KEY,
            module_key="lowdown", base_dir=tmp / "editorial")


def _publish(db, tmp, text=ORIGINAL):
    _write_lowdown(tmp, text)
    with Storage(db) as s:
        _ready(s, tmp)
        return publish_assembled_issue(s, LEAGUE, SEASON, KEY,
                                       published_dir=tmp / "published",
                                       base_dir=tmp / "editorial")


def _revise(db, tmp, text, note="a correction"):
    _write_lowdown(tmp, text)
    with Storage(db) as s:
        _ready(s, tmp)
        return revise_issue(s, LEAGUE, SEASON, KEY, note=note,
                            published_dir=tmp / "published",
                            base_dir=tmp / "editorial")


def _state(db, tmp) -> dict:
    """Everything a publication leaves behind, in one place."""
    pdir = tmp / "published" / LEAGUE.slug / SEASON
    files = sorted(p.name for p in pdir.iterdir()) if pdir.exists() else []
    with Storage(db) as s:
        row = s.get_issue(LEAGUE.slug, SEASON, KEY) or {}
        snap = s.latest_sync_snapshot(LEAGUE.slug, SEASON) or {}
    return {"files": files, "status": row.get("status"),
            "path": row.get("published_path"),
            "pinned": bool(snap.get("reviewed_at")),
            "published": is_published(LEAGUE.slug, SEASON, KEY,
                                      published_dir=tmp / "published")}


def _arm(monkeypatch, owner, name):
    """Make `owner.name` raise Boom exactly once, then behave."""
    real = getattr(owner, name)
    fired = []

    def wrapped(*a, **k):
        if not fired:
            fired.append(True)
            raise Boom(f"injected at {name}")
        return real(*a, **k)

    monkeypatch.setattr(owner, name, wrapped)
    return fired


# ------------------------------------------------ before the file lands

def test_a_refused_publish_leaves_nothing_behind(env):
    """The gate fires before anything is written: no file, no temp, no row,
    no pin, and the directory does not say published. (A test marker; the
    ROUGH DRAFT marker is a warning he may publish over, by design.)"""
    db, tmp = env
    with pytest.raises(PublishError, match="TEST DRAFT"):
        _publish(db, tmp, "TEST DRAFT\n\nNot real words.\n")
    st = _state(db, tmp)
    assert st["files"] == []
    assert st["status"] is None and st["path"] is None
    assert not st["pinned"] and not st["published"]


@pytest.mark.parametrize("boundary", ["during the temp write", "before the rename"])
def test_a_fault_before_the_file_lands_is_not_a_publication(env, monkeypatch, boundary):
    """The temp file may survive; it is never a publication. Nothing in the
    database claims one, and the same call again finishes cleanly."""
    db, tmp = env
    if boundary == "during the temp write":
        fired = _arm(monkeypatch, pub.os, "fsync")
    else:
        fired = _arm(monkeypatch, pub, "_rename_with_retry")
    with pytest.raises(Boom):
        _publish(db, tmp)
    assert fired
    st = _state(db, tmp)
    assert f"{KEY}.json" not in st["files"]
    assert all(f.endswith(".tmp") for f in st["files"]), st["files"]
    assert st["status"] is None and st["path"] is None
    assert not st["pinned"] and not st["published"]

    path = _publish(db, tmp)
    st = _state(db, tmp)
    assert st["files"] == [f"{KEY}.json"], "the temp is gone and one file shipped"
    assert st["status"] == "published" and st["path"] == path.as_posix()
    assert st["pinned"] and st["published"]
    assert json.loads(path.read_text(encoding="utf-8"))["issue_key"] == KEY


# ------------------------------------------------- after the file lands

@pytest.mark.parametrize("boundary", ["before the row", "between the row and the pin"])
def test_a_fault_after_the_file_lands_is_finished_by_publishing_again(
        env, monkeypatch, boundary):
    """The file IS the publication. The row and the pin are one
    transaction, so a fault between them rolls the row back too -- which
    is the state the old code could not produce and the old readers could
    not tell apart from unpublished. Publishing again adopts the file
    byte for byte and writes both halves."""
    db, tmp = env
    name = "set_issue_status" if boundary == "before the row" else "mark_sync_reviewed"
    fired = _arm(monkeypatch, Storage, name)
    with pytest.raises(Boom):
        _publish(db, tmp)
    assert fired
    st = _state(db, tmp)
    assert st["files"] == [f"{KEY}.json"]
    assert st["published"], "the directory answers: it shipped"
    assert st["status"] is None, "no row survived the rolled-back transaction"
    assert not st["pinned"]
    path = tmp / "published" / LEAGUE.slug / SEASON / f"{KEY}.json"
    frozen = path.read_bytes()

    again = _publish(db, tmp)
    assert again == path and path.read_bytes() == frozen, \
        "adopting the file never rewrites it, provenance included"
    st = _state(db, tmp)
    assert st["files"] == [f"{KEY}.json"], "no second file, no correction, no temp"
    assert st["status"] == "published" and st["path"] == path.as_posix()
    assert st["pinned"]


def test_publishing_twice_is_one_publication(env):
    db, tmp = env
    first = _publish(db, tmp)
    frozen = first.read_bytes()
    st1 = _state(db, tmp)
    assert _publish(db, tmp) == first
    assert first.read_bytes() == frozen
    st2 = _state(db, tmp)
    assert st2["files"] == [f"{KEY}.json"]
    assert st2 == st1


# ------------------------------------------------------------ corrections

@pytest.mark.parametrize("boundary", ["before the rename", "before the row"])
def test_a_correction_that_faults_is_finished_by_correcting_again(
        env, monkeypatch, boundary):
    """Same two halves, same rule. A correction that wrote r2 and lost the
    row is what a retry of the same correction finds on disk, and it
    adopts r2 rather than refusing it as identical or minting an r3."""
    db, tmp = env
    original = _publish(db, tmp)
    frozen = original.read_bytes()
    with Storage(db) as s:
        # A newer sync since the original shipped, so the correction's own
        # pin is observable rather than a repeat of the first one.
        s.record_sync_snapshot(league_slug=LEAGUE.slug, season=SEASON, week=1,
                               payload={"week": 1, "n": 2})
    assert not _state(db, tmp)["pinned"]

    if boundary == "before the rename":
        fired = _arm(monkeypatch, pub, "_rename_with_retry")
    else:
        fired = _arm(monkeypatch, Storage, "set_issue_status")
    with pytest.raises(Boom):
        _revise(db, tmp, CORRECTED)
    assert fired
    st = _state(db, tmp)
    assert original.read_bytes() == frozen
    assert st["path"] == original.as_posix(), "the row still points at the original"
    assert not st["pinned"]
    if boundary == "before the rename":
        assert f"{KEY}.r2.json" not in st["files"]
        assert all(f == f"{KEY}.json" or f.endswith(".tmp") for f in st["files"])
    else:
        assert st["files"] == [f"{KEY}.json", f"{KEY}.r2.json"]

    r2 = _revise(db, tmp, CORRECTED)
    assert r2.name == f"{KEY}.r2.json"
    st = _state(db, tmp)
    assert st["files"] == [f"{KEY}.json", f"{KEY}.r2.json"]
    assert st["path"] == r2.as_posix() and st["status"] == "published"
    assert st["pinned"]
    assert original.read_bytes() == frozen


def test_a_finished_correction_still_refuses_an_identical_one(env):
    db, tmp = env
    _publish(db, tmp)
    _revise(db, tmp, CORRECTED)
    with pytest.raises(PublishError, match="identical"):
        _revise(db, tmp, CORRECTED)
    assert _state(db, tmp)["files"] == [f"{KEY}.json", f"{KEY}.r2.json"]


# ----------------------------------------------------------- reconcile

def test_reconcile_finishes_what_is_on_disk_and_leaves_the_rest_alone(env, monkeypatch):
    """The job runner's unchanged branch calls this: the text equals what
    is on disk, so nothing is frozen, but a row that fell behind the file
    is brought up to it. Twice is a no-op, and an unpublished issue gets
    no row invented for it."""
    db, tmp = env
    _arm(monkeypatch, Storage, "set_issue_status")
    with pytest.raises(Boom):
        _publish(db, tmp)
    assert _state(db, tmp)["status"] is None

    with Storage(db) as s:
        adopted = reconcile_publication(s, LEAGUE, SEASON, KEY, None,
                                        published_dir=tmp / "published")
    assert adopted.name == f"{KEY}.json"
    st = _state(db, tmp)
    assert st["status"] == "published" and st["path"] == adopted.as_posix()
    assert st["pinned"]

    with Storage(db) as s:
        before = s.get_issue(LEAGUE.slug, SEASON, KEY)
        reconcile_publication(s, LEAGUE, SEASON, KEY, None,
                              published_dir=tmp / "published")
        assert s.get_issue(LEAGUE.slug, SEASON, KEY) == before
        assert reconcile_publication(s, LEAGUE, SEASON, "week-01", 1,
                                     published_dir=tmp / "published") is None
        assert s.get_issue(LEAGUE.slug, SEASON, "week-01") is None


def test_is_published_reads_the_directory_not_the_row(env):
    """The two states the row used to get wrong: published over nothing,
    and nothing over a published file."""
    db, tmp = env
    with Storage(db) as s:
        s.set_issue_status(league_slug=LEAGUE.slug, season=SEASON,
                           issue_key=KEY, status="published")
    assert not is_published(LEAGUE.slug, SEASON, KEY, published_dir=tmp / "published")
    write_snapshot_atomically(
        tmp / "published" / LEAGUE.slug / SEASON / "week-09.json",
        {"league": LEAGUE.slug, "season": SEASON, "issue_key": "week-09"})
    assert is_published(LEAGUE.slug, SEASON, "week-09", published_dir=tmp / "published")
    # and the default directory is the configured one, read at call time
    assert is_published(LEAGUE.slug, SEASON, "week-09")


# --------------------------------------------------- the file primitive

def test_a_frozen_snapshot_is_never_overwritten_even_by_the_writer(tmp_path):
    path = tmp_path / "x" / f"{KEY}.json"
    write_snapshot_atomically(path, {"a": 1})
    with pytest.raises(PublishError, match="never overwritten"):
        write_snapshot_atomically(path, {"a": 2})
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1}
    assert sorted(p.name for p in path.parent.iterdir()) == [f"{KEY}.json"]


def test_a_stale_temp_from_a_crash_is_overwritten_not_trusted(tmp_path):
    path = tmp_path / f"{KEY}.json"
    path.with_name(f"{KEY}.json.tmp").write_text("{ \"truncated\": ", encoding="utf-8")
    write_snapshot_atomically(path, {"a": 1})
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1}
    assert sorted(p.name for p in tmp_path.iterdir()) == [f"{KEY}.json"]


def test_the_temp_file_is_invisible_to_every_reader(tmp_path):
    """`.json.tmp` matches no `*.json` glob: the family, the site build and
    the Desk all read past a crashed attempt."""
    pdir = tmp_path / "published"
    snap = {"league": LEAGUE.slug, "season": SEASON, "issue_key": KEY,
            "issue_label": "Draft Issue", "published_at": "2027-08-01T00:00:00+00:00",
            "sections": [], "matchups": [], "inputs": {}}
    write_snapshot_atomically(pdir / LEAGUE.slug / SEASON / f"{KEY}.json", snap)
    (pdir / LEAGUE.slug / SEASON / f"{KEY}.json.tmp").write_text("{ half", encoding="utf-8")
    assert [p.name for p in snapshot_family(pdir, LEAGUE.slug, SEASON, KEY)] == [f"{KEY}.json"]
    assert [s["issue_key"] for s in site_build._load_snapshots(LEAGUE, pdir)] == [KEY]


def test_the_site_build_names_a_snapshot_it_cannot_read(tmp_path):
    """The failure that took both leagues' builds down with a bare
    JSONDecodeError. It cannot come from a publish any more; if something
    else writes here, the message says which file."""
    pdir = tmp_path / "published"
    bad = pdir / LEAGUE.slug / SEASON / "week-03.json"
    bad.parent.mkdir(parents=True)
    bad.write_text("{ \"league\": \"surfeit\", ", encoding="utf-8")
    with pytest.raises(RuntimeError, match="week-03.json"):
        site_build._load_snapshots(LEAGUE, pdir)


# ------------------------------------------------------ the direct route

def test_the_direct_publish_route_will_not_race_a_live_job(env, monkeypatch):
    """The one caller that did not go through the job table. It now asks
    the table first and sends him to the progress panel if a publish of
    this issue is already running, rather than starting a second one."""
    from leaguepage import publish_jobs
    from leaguepage.desk import create_app

    db, tmp = env
    _write_lowdown(tmp, ORIGINAL)
    with Storage(db) as s:
        _ready(s, tmp)
    monkeypatch.setattr(publish_jobs, "get_job_for",
                        lambda *a, **k: {"job_id": "j1", "active": True})
    client = TestClient(create_app(db_path=db))
    r = client.post(f"/commissioner/{LEAGUE.slug}/{SEASON}/issue/{KEY}/publish",
                    follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].endswith(f"/issue/{KEY}/edit/publish")
    assert _state(db, tmp)["files"] == []
