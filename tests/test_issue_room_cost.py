"""The Issue Room's load cost, pinned.

Measured on the live database before this existed: the Room asked
`compute_week` eighteen times per page for one week (twenty-four on
Disco), loaded the reference board seventy times and read eight thousand
player rows -- 17,939 SQL statements per request on The Surfeit, 42,208 on
Disco. Every helper opens its own Storage and computes what it needs.

The fix is a request-scoped memo, opened by the Desk for GETs only. These
tests compare the same page computed cold and memoised, in the same
process, so the bound is relative rather than a number that drifts with
the fixture.
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
from leaguepage import request_memo
from leaguepage.config import get_league
from leaguepage.desk import create_app
from leaguepage.storage import Storage

from fixtures import populate_league, populate_matchups
from season import stock_rosters, synthetic_adp

SEASON = "2027"
LG = get_league("surfeit")
ROOM = f"/commissioner/surfeit/{SEASON}/issue/week-02/room"


class Meter:
    """Counts SQL statements and player-row reads across every connection
    the app opens."""

    def __init__(self):
        self.sql = 0
        self.player_reads: list[str] = []
        self.connections = 0

    def trace(self, statement: str) -> None:
        self.sql += 1
        m = re.search(r"FROM players WHERE player_id = '?([^' ]+)'?", statement)
        if m:
            self.player_reads.append(m.group(1))

    def reset(self):
        self.sql, self.player_reads, self.connections = 0, [], 0


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(ib, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(mp, "EDITORIAL_DIR", tmp_path / "editorial")
    monkeypatch.setattr(mp, "load_managers", lambda: {})
    monkeypatch.setattr(mp, "load_coalitions",
                        lambda: {"identities": {}, "coalitions": [], "relationships": []})
    import leaguepage.adp as adp_mod
    import leaguepage.team_analytics as ta_mod
    board = synthetic_adp(12)
    monkeypatch.setattr(adp_mod, "load_adp_for_league", lambda league, *a, **k: board)
    monkeypatch.setattr(ta_mod, "load_adp_for_league", lambda league, *a, **k: board)
    db = tmp_path / "t.sqlite3"
    with Storage(db) as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        stock_rosters(s, LG, 10)
        s.set_meta("current_week", "2")
        for wk in (1, 2):
            populate_matchups(s, LG, week=wk, teams=10,
                              scores={rid: 90.0 + rid + wk for rid in range(1, 11)})
    meter = Meter()
    real_connect = sqlite3.connect

    def counting_connect(*a, **k):
        meter.connections += 1
        conn = real_connect(*a, **k)
        conn.set_trace_callback(meter.trace)
        return conn

    monkeypatch.setattr(sqlite3, "connect", counting_connect)
    return TestClient(create_app(db_path=db)), meter, db


def test_a_room_get_computes_each_read_once(env, monkeypatch):
    client, meter, _db = env
    monkeypatch.setattr(request_memo, "ENABLED", False)
    assert client.get(ROOM).status_code == 200
    cold_sql, cold_reads = meter.sql, list(meter.player_reads)
    assert cold_sql > 0 and cold_reads

    meter.reset()
    monkeypatch.setattr(request_memo, "ENABLED", True)
    assert client.get(ROOM).status_code == 200
    warm_sql, warm_reads = meter.sql, list(meter.player_reads)
    assert warm_sql < cold_sql / 2, f"memoised {warm_sql} vs cold {cold_sql}"
    assert len(warm_reads) == len(set(warm_reads)), "no player row is read twice"
    assert len(warm_reads) < len(cold_reads)


def test_a_scope_computes_the_week_once_across_connections(env):
    """Every helper opens its own Storage. The memo keys on the database,
    not the connection, so the second helper gets the first one's answer."""
    _client, _meter, db = env
    token = request_memo.begin()
    try:
        with Storage(db) as s:
            first = mp.compute_week(s, LG, 2)
            assert mp.compute_week(s, LG, 2) is first
        with Storage(db) as other:
            assert mp.compute_week(other, LG, 2) is first
            assert mp.compute_week(other, LG, 1) is not first, "a different week is a different key"
    finally:
        request_memo.end(token)


def test_writes_never_see_a_memo(env):
    """A POST that changes intent and reads it back must see its own
    write, so no scope is opened for it. Probed through the app the way a
    route would experience it."""
    client, _meter, _db = env
    app = client.app

    @app.get("/memo-probe")
    def probe_get():
        return {"active": request_memo.active()}

    @app.post("/memo-probe")
    def probe_post():
        return {"active": request_memo.active()}

    assert client.get("/memo-probe").json() == {"active": True}
    assert client.post("/memo-probe").json() == {"active": False}
    assert request_memo.active() is False, "the scope ends with the request"


def test_outside_a_scope_nothing_is_cached(tmp_path):
    with Storage(tmp_path / "t.sqlite3") as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        populate_matchups(s, LG, week=1, teams=10)
        a = mp.compute_week(s, LG, 1)
        b = mp.compute_week(s, LG, 1)
        assert a is not b, "scripts and the site build compute fresh every time"
        token = request_memo.begin()
        try:
            c = mp.compute_week(s, LG, 1)
            assert mp.compute_week(s, LG, 1) is c
        finally:
            request_memo.end(token)
        assert mp.compute_week(s, LG, 1) is not c


def test_a_write_inside_a_scope_is_not_hidden_by_the_memo(tmp_path):
    """The reason writes get no scope: intent written mid-request must be
    visible to the next read. Stated as the failure a scope would cause."""
    with Storage(tmp_path / "t.sqlite3") as s:
        populate_league(s, LG, teams=10, rounds=3, picks="complete", season=SEASON)
        populate_matchups(s, LG, week=1, teams=10)
        before = mp.compute_week(s, LG, 1)
        sm = before["scored"][0]
        rids = [t["roster_id"] for t in sm["matchup"]["teams"]]
        s.set_matchup_state(league_slug=LG.slug, season=SEASON, week=1, roster_ids=rids,
                            slug=sm["matchup"]["matchup_slug"], prominence_override="FEATURE")
        after = mp.compute_week(s, LG, 1)
        assert next(x for x in after["scored"]
                    if x["matchup"]["key"] == sm["matchup"]["key"])["state"]["prominence_override"] == "FEATURE"


def test_no_get_mutates_a_memoised_value(env, monkeypatch):
    """The cached object is the object. The draft review used to rename
    the teams on the memoised draft analysis in place, so any other reader
    of it in the same request would have seen public names or Sleeper
    names depending on who ran first."""
    import copy

    client, _meter, _db = env
    filled: list[tuple] = []

    class Recording(dict):
        def __setitem__(self, key, value):
            filled.append((key, value, copy.deepcopy(value)))
            super().__setitem__(key, value)

    monkeypatch.setattr(request_memo, "begin",
                        lambda: request_memo._memo.set(Recording()))
    for path in (ROOM, f"/commissioner/surfeit/{SEASON}/draft-review",
                 "/commissioner/inbox?league=surfeit"):
        filled.clear()
        assert client.get(path).status_code == 200, path
        assert filled, f"{path} memoised nothing"
        changed = sorted({key[1] for key, value, before in filled if value != before})
        assert not changed, f"{path} mutated memoised {changed}"


def test_the_site_build_computes_each_read_once_and_renders_the_same_pages(env, monkeypatch, tmp_path):
    """The build pays what the Desk stopped paying: the inbox behind the
    front page recomputes the week the pages already computed. One scope
    around the build, every page byte-identical."""
    from leaguepage.site_build import build_site

    _client, meter, db = env

    def build(out):
        with Storage(db) as s:
            build_site(s, out_dir=out, published_dir=tmp_path / "published",
                       editorial_dir=tmp_path / "editorial", leagues=[LG])
        return {p.relative_to(out).as_posix(): p.read_bytes()
                for p in out.rglob("*") if p.is_file()}

    monkeypatch.setattr(request_memo, "ENABLED", False)
    meter.reset()
    cold = build(tmp_path / "dist_cold")
    cold_sql = meter.sql
    monkeypatch.setattr(request_memo, "ENABLED", True)
    meter.reset()
    warm = build(tmp_path / "dist_warm")
    assert cold and warm.keys() == cold.keys()
    assert all(warm[k] == cold[k] for k in cold), [k for k in cold if warm[k] != cold[k]]
    assert meter.sql < cold_sql / 2, f"memoised {meter.sql} vs cold {cold_sql}"


def _count_assemblies(monkeypatch):
    """Wrap assemble_issue in every module that bound it by name."""
    import leaguepage.issue_builder as ib_mod

    calls: list[tuple] = []
    real = ib_mod.assemble_issue.__wrapped__ if hasattr(ib_mod.assemble_issue, "__wrapped__") \
        else ib_mod.assemble_issue

    def counting(*a, **k):
        calls.append((a[1].slug, a[2], a[3], k.get("week"), k.get("enforce", False)))
        return real(*a, **k)

    wrapped = request_memo.cached(lambda storage, league, season, issue_key, **k: (
        request_memo.db_of(storage), league.slug, season, issue_key,
        str(k.get("base_dir")) if k.get("base_dir") else None, k.get("week"), bool(k.get("enforce"))))(counting)
    for name, mod in list(sys.modules.items()):
        if name.startswith("leaguepage") and getattr(mod, "assemble_issue", None) is ib_mod.assemble_issue:
            monkeypatch.setattr(mod, "assemble_issue", wrapped)
    return calls


def test_one_room_request_assembles_the_issue_once(env, monkeypatch):
    """Measured on the live copy: three assemblies per Room GET -- the
    blockers list, the publish-state check and the QA report -- with
    identical inputs. One request, one assembly."""
    client, _meter, _db = env
    calls = _count_assemblies(monkeypatch)
    assert client.get(ROOM).status_code == 200
    full = [c for c in calls if c[1:4] == (SEASON, "week-02", 2)]
    assert len(full) == 1, calls
    # the memo scope ended with the request; a second GET assembles again
    assert client.get(ROOM).status_code == 200
    assert len([c for c in calls if c[1:4] == (SEASON, "week-02", 2)]) == 2


def test_the_room_runs_each_archive_search_once(env):
    """90 FTS queries on one live Room GET, 18 distinct. The memo keys the
    search on its text, so the page pays for each distinct term once."""
    client, meter, _db = env
    fts: list[str] = []
    real_trace = meter.trace

    def trace(statement):
        real_trace(statement)
        if "archive_fts MATCH" in statement:
            fts.append(statement)

    meter.trace = trace
    assert client.get(ROOM).status_code == 200
    meter.reset()
    fts.clear()
    assert client.get(ROOM).status_code == 200
    assert len(fts) == len(set(fts)), f"{len(fts)} searches, {len(set(fts))} distinct"


def test_the_injury_vocabulary_does_not_drag_in_the_http_stack():
    """Five analytics modules import OUT_STATUSES from the Sleeper client
    and never make a request. The client imports `requests` where it
    builds a session, so those imports stay light."""
    import subprocess

    code = ("import sys, leaguepage.story_signals, leaguepage.coherence, "
            "leaguepage.transaction_analysis; print('requests' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=str(Path(__file__).resolve().parent.parent))
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "False"
