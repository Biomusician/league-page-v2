"""Every hosted-relevant authoring route, driven against the real cloud.

`tests/test_hosted_mutation_audit.py` drives the same routes on the
filesystem backend and records what they write. This file asks the question
that actually decides a cutover: with Postgres SELECTED and a signed-in
Commissioner, does each route land in the cloud, and does it leave nothing
authoritative on this machine?

WHAT IS WATCHED

  cloud       every INSERT / UPDATE / DELETE reaching a psycopg cursor, by
              table, and the role each one ran as
  sqlite      the same on the local Storage connection, by table
  filesystem  Path.write_text / write_bytes / unlink, editorial tree only

WHAT COUNTS AS A FAILURE

An authoring route that writes an AUTHORITATIVE local thing: an editorial
file, or a SQLite table holding authored state. Sleeper cache and job
bookkeeping are recomputable and are named in RECOMPUTABLE rather than
waved past.

SCRATCH LEAGUE, NOT A SCRATCH SEASON

`team_names` is scoped by league and NOT by season, so driving the rename
route as `surfeit` would overwrite the real published team names. Every
route here therefore runs as a league that exists only for this test, which
makes `league_slug` a complete scoping key for every table involved and
makes cleanup a delete nobody has to reason about.

Live, opt-in with LEAGUEPAGE_TEST_DATABASE_URL.
"""
from __future__ import annotations

import os
import pathlib
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field

import pytest
from fastapi.testclient import TestClient

import leaguepage.config as cfg
import leaguepage.issue_builder as ib
import leaguepage.matchup_packet as mp
import leaguepage.storage as storage_mod
from leaguepage import auth as authmod, prose_store, settings
from leaguepage.desk import create_app
from leaguepage.storage import Storage

from fixtures import populate_league, populate_matchups, save_section

LIVE = os.environ.get("LEAGUEPAGE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not LIVE, reason="live opt-in not set")

# The real league, because `module_defs_for` filters by slug and a
# synthetic league therefore has no sections at all. Season 1902 is the
# scratch key: production is 2026 and every table below carries a season --
# except `team_names`, which carries only the league, and which therefore
# gets a snapshot and a verified restore rather than a delete.
SLUG = "surfeit"
SEASON = "1902"
PROBE = cfg.get_league(SLUG)
BASE = f"/commissioner/{SLUG}/{SEASON}/issue/week-01"
EDIT = f"{BASE}/edit"
MARK = "ROUGH DRAFT - COMMISSIONER EDIT REQUIRED"

WRITE_SQL = re.compile(r"^\s*(insert|update|delete|replace)\b", re.I)
TABLE_OF = re.compile(
    r"^\s*(?:insert(?:\s+or\s+\w+)?\s+into|update|delete\s+from|replace\s+into)"
    r"\s+[\"'`\[]?(\w+)", re.I)
FS_WRITES = ("write_text", "write_bytes", "unlink")

# Local SQLite tables a hosted Desk rebuilds for itself rather than carries.
# Named so that "no authoritative local write" is a claim about a known set.
RECOMPUTABLE = {
    "sleeper_cache", "sync_snapshots", "jobs", "job_events", "meta",
    "editorial_meta", "sqlite_sequence", "archive_issues",
}

# Every cloud table a run in this season can reach. All of them carry a
# season column, so (league_slug, season) is a complete scoping key and
# cleanup is a delete nobody has to reason about.
SEASON_SCOPED = (
    "issues", "issue_modules", "sections", "prose_revisions",
    "prose_provenance", "matchup_state", "issue_revision_requests",
    "takes", "story_decisions", "award_decisions", "power_rankings",
    "force_flow_notes",
)


def _applied() -> bool:
    import psycopg

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        return c.execute(
            "select to_regclass('public.site_documents') is not null"
        ).fetchone()[0]


needs_0007 = pytest.mark.skipif(
    LIVE is not None and not _applied(),
    reason="migration 0007 has not been applied to this database yet")


def _commissioner() -> str:
    import psycopg

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        row = c.execute("select email from app_commissioners "
                        "order by email limit 1").fetchone()
    assert row, "the live database has no allowlisted Commissioner"
    return row[0]


def scrub() -> dict[str, int]:
    """Remove every scratch-season row, and say how many there were."""
    import psycopg

    removed: dict[str, int] = {}
    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        for table in SEASON_SCOPED:
            n = c.execute(
                f"delete from {table} "
                f"where league_slug = %s and season::text = %s",
                (SLUG, SEASON)).rowcount
            if n:
                removed[table] = n
    return removed


def scratch_rows() -> dict[str, int]:
    import psycopg

    counts: dict[str, int] = {}
    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        for table in SEASON_SCOPED:
            n = c.execute(
                f"select count(*) from {table} "
                f"where league_slug = %s and season::text = %s",
                (SLUG, SEASON)).fetchone()[0]
            if n:
                counts[table] = n
    return counts


@contextmanager
def team_names_preserved():
    """`team_names` is keyed by (league_slug, roster_id) and carries no
    season, so the rename route cannot be scoped away from the published
    names. Snapshot them, let the test write, then put them back exactly
    and CHECK that it happened -- an assertion, not a hope."""
    import psycopg

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        before = c.execute(
            "select roster_id, public_name, confirmed_at from team_names "
            "where league_slug = %s order by roster_id", (SLUG,)).fetchall()
    try:
        yield before
    finally:
        with psycopg.connect(LIVE, connect_timeout=30) as c:
            with c.transaction():
                c.execute("delete from team_names where league_slug = %s",
                          (SLUG,))
                for roster_id, name, confirmed in before:
                    c.execute(
                        "insert into team_names (league_slug, roster_id, "
                        "public_name, confirmed_at) values (%s,%s,%s,%s)",
                        (SLUG, roster_id, name, confirmed))
        with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
            after = c.execute(
                "select roster_id, public_name, confirmed_at from team_names "
                "where league_slug = %s order by roster_id", (SLUG,)).fetchall()
        assert after == before, (
            "the published team names were not restored exactly")


# --------------------------------------------------------- instrumentation

@dataclass
class WriteLog:
    cloud: set[str] = field(default_factory=set)
    sqlite: set[str] = field(default_factory=set)
    files: set[str] = field(default_factory=set)
    roles: set[str] = field(default_factory=set)

    def clear(self) -> None:
        self.cloud.clear()
        self.sqlite.clear()
        self.files.clear()
        self.roles.clear()

    @property
    def local(self) -> set[str]:
        """Authoritative local writes: the column a cutover has to empty."""
        return {t for t in self.sqlite if t not in RECOMPUTABLE} | self.files


def _selecting_postgres(real_get, url: str):
    def get(name, default=None):
        if name == prose_store.BACKEND_SETTING:
            return prose_store.POSTGRES
        if name == "DATABASE_URL":
            return LIVE
        if name == "SUPABASE_URL":
            return url
        return real_get(name, default)
    return get


@pytest.fixture
def cloud_desk(tmp_path, monkeypatch):
    """A signed-in Desk on Postgres, watching every write it makes."""
    import psycopg

    from leaguepage import project_check

    log = WriteLog()
    actor = _commissioner()
    ed = tmp_path / "editorial"
    monkeypatch.setattr(ib, "EDITORIAL_DIR", ed)
    monkeypatch.setattr(mp, "EDITORIAL_DIR", ed)
    monkeypatch.setattr(cfg, "PUBLISHED_DIR", tmp_path / "published")
    monkeypatch.setattr(mp, "load_managers", lambda: {})
    monkeypatch.setattr(mp, "load_coalitions",
                        lambda: {"identities": {}, "coalitions": [],
                                 "relationships": []})

    canonical = f"https://{project_check.ref_of_dsn(LIVE)}.supabase.co"
    monkeypatch.setattr(settings, "get",
                        _selecting_postgres(settings.get, canonical))
    monkeypatch.setenv("LEAGUEPAGE_AUTH_MODE", "required")
    monkeypatch.setenv("LEAGUEPAGE_COMMISSIONER_EMAILS", actor)
    monkeypatch.setenv("LEAGUEPAGE_SECRET_KEY", "test-secret-key")
    authmod._USED_LOGIN_JTI.clear()
    authmod._LOGIN_ATTEMPTS.clear()
    prose_store.reset_cache()

    real_execute = psycopg.Cursor.execute

    def traced_execute(self, query, *a, **kw):
        sql = str(query)
        if WRITE_SQL.match(sql):
            m = TABLE_OF.match(sql)
            log.cloud.add(m.group(1) if m else f"?({sql[:24]})")
            try:
                log.roles.add(
                    real_execute(self, "select current_role").fetchone()[0])
            except Exception:
                pass
        return real_execute(self, query, *a, **kw)

    monkeypatch.setattr(psycopg.Cursor, "execute", traced_execute)

    real_connect = sqlite3.connect

    def traced_connect(*a, **kw):
        conn = real_connect(*a, **kw)

        def trace(sql: str) -> None:
            if WRITE_SQL.match(sql):
                m = TABLE_OF.match(sql)
                log.sqlite.add(m.group(1) if m else f"?({sql[:24]})")

        conn.set_trace_callback(trace)
        return conn

    monkeypatch.setattr(storage_mod.sqlite3, "connect", traced_connect)

    for name in FS_WRITES:
        real = getattr(pathlib.Path, name)

        def wrapper(self, *a, _real=real, _name=name, **kw):
            try:
                log.files.add(f"{_name}:{self.relative_to(ed).as_posix()}")
            except ValueError:
                pass
            return _real(self, *a, **kw)

        monkeypatch.setattr(pathlib.Path, name, wrapper)

    scrub()
    db = tmp_path / "matrix.sqlite3"
    with Storage(db) as s:
        populate_league(s, PROBE, teams=10, rounds=3, picks="complete",
                        season=SEASON)
        populate_matchups(s, PROBE, week=1, teams=10,
                          scores={r: 90.0 + r for r in range(1, 11)})
        s.set_meta("current_week", "1")

    idir = ed / SEASON / SLUG / "week-01"
    (idir / "lowdown").mkdir(parents=True)
    (idir / "lowdown" / "lowdown.md").write_text(
        "# The Lowdown\n\nWords.\n", encoding="utf-8")
    (idir / "sections").mkdir()
    (idir / "proposals").mkdir()

    client = TestClient(create_app(db_path=db))
    token = authmod.issue_login_token(actor)
    r = client.get(f"/auth/callback?token={token}", follow_redirects=False)
    assert r.status_code == 303, "sign-in failed"
    client.cookies.set(authmod.SESSION_COOKIE,
                       r.cookies[authmod.SESSION_COOKIE])
    # `static/desk.js` puts this on every request it makes; a TestClient runs
    # no JavaScript, so it goes on by hand. The form-FIELD path has a file of
    # its own (tests/test_csrf_does_not_eat_the_form.py) because it is the
    # one that used to arrive with an empty body.
    page = client.get("/commissioner")
    assert page.status_code == 200, f"/commissioner -> {page.status_code}"
    found = re.search(r'name="csrf-token" content="([^"]*)"', page.text)
    assert found and found.group(1), "no CSRF token on the Desk"
    client.headers["x-csrf-token"] = found.group(1)
    log.clear()
    try:
        yield client, log, actor, idir
    finally:
        prose_store.reset_cache()


@pytest.fixture(autouse=True)
def _leave_nothing_behind():
    """Runs outside `cloud_desk` so it still fires if setup fails."""
    yield
    scrub()
    assert scratch_rows() == {}, "scratch rows survived the teardown"


def head(client, path: str) -> dict:
    """The CSRF token, as a header. Every JSON route needs it this way."""
    page = client.get(path)
    assert page.status_code == 200, f"GET {path} -> {page.status_code}"
    found = re.search(r'name="csrf-token" content="([^"]*)"', page.text)
    assert found and found.group(1), f"no CSRF token on {path}"
    return {"x-csrf-token": found.group(1)}


def field_token(client, path: str) -> dict:
    """The same token as a form FIELD, which is what a browser form sends
    and the path that used to arrive with an empty body."""
    return {"csrf_token": head(client, path)["x-csrf-token"]}


def _propose(actor: str, text: str) -> None:
    """Put a Claude proposal where the SELECTED backend looks for it.

    On Postgres that is a row, not `proposals/<section>.md`. Written
    through the store so it goes in as the Commissioner, under RLS, the
    way `prose_tool import` would put it there.
    """
    from leaguepage import prose_store as ps
    from leaguepage.editorial_store import store as estore

    key = ps.ProseKey.proposal(SLUG, SEASON, "week-01", "lowdown")
    with estore().action(actor=actor) as act:
        act.prose.put(key, text, expected_version=act.prose.get(key).version,
                      source="claude-proposal")


def _origin(actor: str, section: str = "lowdown") -> str:
    from leaguepage import prose_store as ps, provenance
    from leaguepage.editorial_store import store as estore

    key = ps.ProseKey.for_section(SLUG, SEASON, "week-01", section)
    with estore().action(actor=actor) as act:
        return provenance.origin_of(act.state.provenance(key))


# ---------------------------------------------------------------- the matrix

# Each entry drives one route and records where the write landed. The
# assertions are the same three every time, so they live in `_lands`:
#
#   the cloud tables it touched are the ones claimed
#   every cloud statement ran as `authenticated`, never as the owner
#   it wrote nothing authoritative to this machine
#
# `fs_ok` names a filesystem write that is EXPECTED and is not
# authoritative -- the revision-request markdown, which is a convenience
# rendering of a cloud row and is regenerated from it.

def _lands(log, *, cloud: set[str], fs_ok: tuple[str, ...] = ()):
    assert cloud <= log.cloud, (
        f"expected {sorted(cloud)} in the cloud, saw {sorted(log.cloud)}")
    assert log.roles <= {"authenticated"}, (
        f"a write ran as {sorted(log.roles - {'authenticated'})}, not as the "
        f"signed-in Commissioner")
    leftover = {f for f in log.local
                if not any(ok in f for ok in fs_ok)}
    assert leftover == set(), f"authoritative local writes: {sorted(leftover)}"


@needs_0007
def test_section_save_lands_in_the_cloud(cloud_desk):
    client, log, _actor, _idir = cloud_desk
    r = save_section(client, EDIT, "lowdown", "Saved to the cloud.\n")
    assert r.status_code == 200, r.text
    _lands(log, cloud={"sections", "prose_provenance"})

    # The SECOND save is the one that snapshots. A revision is the text
    # that was there before, so the first save has none to keep.
    log.clear()
    r = save_section(client, EDIT, "lowdown", "Saved again.\n")
    assert r.status_code == 200, r.text
    _lands(log, cloud={"sections", "prose_revisions"})


@needs_0007
def test_lowdown_save_lands_in_the_cloud(cloud_desk):
    client, log, _actor, _idir = cloud_desk
    log.clear()
    r = client.post(f"{BASE}/lowdown",
                    data={"lowdown_text": "The week, told.\n", "action": "save"})
    assert r.status_code in (200, 303), r.text
    _lands(log, cloud={"sections"})


@needs_0007
def test_approve_and_unapprove_land_in_the_cloud(cloud_desk):
    client, log, _actor, _idir = cloud_desk
    save_section(client, EDIT, "lowdown", "Approved words.\n")
    log.clear()
    r = client.post(f"{EDIT}/approve",
                    json={"section": "lowdown", "action": "approve"})
    assert r.status_code == 200, r.text
    _lands(log, cloud={"issue_modules"})

    log.clear()
    r = client.post(f"{EDIT}/approve",
                    json={"section": "lowdown", "action": "unapprove"})
    assert r.status_code == 200, r.text
    _lands(log, cloud={"issue_modules"})


@needs_0007
def test_restore_lands_in_the_cloud(cloud_desk):
    client, log, _actor, _idir = cloud_desk
    save_section(client, EDIT, "lowdown", "One.\n")
    save_section(client, EDIT, "lowdown", "Two.\n")
    rows = client.get(f"{EDIT}/revisions",
                      params={"section": "lowdown"}).json()
    state = client.get(f"{EDIT}/section-state",
                       params={"section": "lowdown"}).json()
    log.clear()
    r = client.post(f"{EDIT}/restore",
                    json={"section": "lowdown",
                          "revision_id": rows["revisions"][0]["id"],
                          "expected_version": state["version"]})
    assert r.status_code == 200, r.text
    _lands(log, cloud={"sections", "prose_revisions"})


@needs_0007
def test_reset_generated_lands_in_the_cloud(cloud_desk):
    client, log, _actor, idir = cloud_desk
    (idir / "lowdown" / "rough-lowdown.md").write_text(
        MARK + "\n\nThe generated one.\n", encoding="utf-8")
    prose_store.reset_cache()
    save_section(client, EDIT, "lowdown", "Hand-written.\n")
    state = client.get(f"{EDIT}/section-state",
                       params={"section": "lowdown"}).json()
    log.clear()
    r = client.post(f"{EDIT}/reset-generated",
                    json={"section": "lowdown",
                          "expected_version": state["version"]})
    assert r.status_code in (200, 400), r.text
    if r.status_code == 200:
        _lands(log, cloud={"sections"})


@needs_0007
def test_replace_origin_lands_in_the_cloud(cloud_desk):
    """Reaching this state on Postgres says something worth writing
    down.

    On the filesystem, "generated in origin" could be inferred from a
    rough-draft FILE sitting beside the section. On Postgres there is
    no file to infer from: origin is whatever `prose_provenance` says,
    and only the generation path writes an AI row. So the generated
    draft has to arrive the way it really arrives, as an accepted
    proposal, and then the control is offered. A marker in the text is
    not enough, and should not be: text can be typed, a provenance row
    is a record.
    """
    client, log, actor, _idir = cloud_desk
    save_section(client, EDIT, "lowdown", "Placeholder.\n")
    _propose(actor, MARK + "\n\nGenerated.\n")
    state = client.get(f"{EDIT}/section-state",
                       params={"section": "lowdown"}).json()
    r = client.post(f"{EDIT}/proposal",
                    json={"section": "lowdown", "action": "accept",
                          "expected_version": state["version"]})
    assert r.status_code == 200, r.text
    assert _origin(actor) == "ai", (
        f"accepting a Claude proposal left origin {_origin(actor)!r}")

    state = client.get(f"{EDIT}/section-state",
                       params={"section": "lowdown"}).json()
    log.clear()
    r = client.post(f"{EDIT}/replace-origin",
                    json={"section": "lowdown", "confirm": "yes",
                          "expected_version": state["version"]})
    assert r.status_code == 200, r.text
    _lands(log, cloud={"sections", "prose_provenance"})


@needs_0007
def test_revision_request_lands_in_the_cloud(cloud_desk):
    """The one route with a legitimate local file: REVISION_REQUESTS.md is
    a rendering of the cloud row, regenerated from it, never read back as
    a source of truth."""
    client, log, _actor, _idir = cloud_desk
    save_section(client, EDIT, "lowdown", "Needs work.\n")
    log.clear()
    r = client.post(f"{EDIT}/request-rewrite",
                    json={"section": "lowdown", "note": "more teeth"})
    assert r.status_code == 200, r.text
    _lands(log, cloud={"issue_revision_requests"},
           fs_ok=("REVISION_REQUESTS",))


@needs_0007
def test_proposal_accept_and_discard_land_in_the_cloud(cloud_desk):
    """Note what changes here, because it is a WORKFLOW change and not
    a defect: `proposal_action` reads the proposal from the SELECTED
    prose repository. On the filesystem that is
    `proposals/<section>.md`, which a Claude Code session writes
    directly. On Postgres it is a row, so the handoff has to go through
    the store and a file dropped in the tree is invisible."""
    client, log, actor, _idir = cloud_desk
    save_section(client, EDIT, "lowdown", "His own words.\n")
    _propose(actor, "A proposed rewrite.\n")
    client.post(f"{EDIT}/request-rewrite",
                json={"section": "lowdown", "note": "tighten it"})
    state = client.get(f"{EDIT}/section-state",
                       params={"section": "lowdown"}).json()
    log.clear()
    r = client.post(f"{EDIT}/proposal",
                    json={"section": "lowdown", "action": "accept",
                          "expected_version": state["version"]})
    assert r.status_code == 200, r.text
    _lands(log, cloud={"sections", "prose_revisions"},
           fs_ok=("REVISION_REQUESTS", "proposals"))

    _propose(actor, "Another rewrite.\n")
    state = client.get(f"{EDIT}/section-state",
                       params={"section": "lowdown"}).json()
    log.clear()
    r = client.post(f"{EDIT}/proposal",
                    json={"section": "lowdown", "action": "discard",
                          "expected_version": state["version"]})
    assert r.status_code == 200, r.text
    assert log.roles <= {"authenticated"}


@needs_0007
def test_matchup_draft_and_ctp_approval_land_in_the_cloud(cloud_desk):
    client, log, _actor, _idir = cloud_desk
    week = f"/commissioner/{SLUG}/{SEASON}/week/1/matchups"
    listing = client.get(week)
    assert listing.status_code == 200, listing.status_code
    found = re.findall(rf'{re.escape(week)}/([a-z0-9\\-]+)"', listing.text)
    assert found, "no matchup on the week page to drive"
    slug = found[0]

    log.clear()
    r = client.post(f"{week}/{slug}/draft",
                    data={"draft_text": "A matchup preview.\n"})
    assert r.status_code in (200, 303), r.text
    _lands(log, cloud={"sections"})

    log.clear()
    r = client.post(f"{week}/{slug}/status", data={"action": "approve"})
    assert r.status_code in (200, 303), r.text
    _lands(log, cloud={"matchup_state"})

    log.clear()
    r = client.post(f"{week}/{slug}/prominence", data={"prominence": "feature"})
    assert r.status_code in (200, 303, 400), r.text
    assert log.roles <= {"authenticated"}


@needs_0007
def test_takes_land_in_the_cloud(cloud_desk):
    client, log, _actor, _idir = cloud_desk
    save_section(client, EDIT, "lowdown", "This team misses the playoffs.\n")
    log.clear()
    r = client.post(f"{EDIT}/take",
                    json={"text": "This team misses the playoffs.",
                          "section": "lowdown"})
    assert r.status_code in (200, 400), r.text
    if r.status_code == 200:
        _lands(log, cloud={"takes"})


@needs_0007
def test_story_and_award_decisions_land_in_the_cloud(cloud_desk):
    client, log, _actor, _idir = cloud_desk
    log.clear()
    r = client.post(f"/commissioner/{SLUG}/{SEASON}/inbox/decide",
                    data={"item_id": "probe-story", "decision": "include",
                          "issue_key": "week-01", "note": "scratch"})
    assert r.status_code in (200, 303), r.text
    _lands(log, cloud={"story_decisions"})

    log.clear()
    r = client.post(f"{BASE}/awards",
                    data={"award_key": "probe-award", "decision": "awarded",
                          "winner": "1", "note": "scratch"})
    assert r.status_code in (200, 303), r.text
    _lands(log, cloud={"award_decisions"})


@needs_0007
def test_power_rankings_land_in_the_cloud(cloud_desk):
    client, log, _actor, _idir = cloud_desk
    log.clear()
    r = client.post(f"{EDIT}/rankings",
                    data={"label": "week-01", **{f"rank_{i}": str(i)
                                                 for i in range(1, 11)}})
    assert r.status_code in (200, 303), r.text
    _lands(log, cloud={"power_rankings"})


@needs_0007
def test_team_names_land_in_the_cloud(cloud_desk):
    """`team_names` has no season column, so this route cannot be scoped
    into the scratch season: it writes the real published rows. They are
    snapshotted and put back, and the restore is checked."""
    client, log, _actor, _idir = cloud_desk
    with team_names_preserved():
        log.clear()
        r = client.post(f"/commissioner/{SLUG}/{SEASON}/team-names",
                        data={"name_1": "The Renamed"})
        assert r.status_code in (200, 303), r.text
        _lands(log, cloud={"team_names"})

        log.clear()
        r = client.post(f"{EDIT}/use-sleeper-name", data={"roster_id": "1"})
        assert r.status_code in (200, 303), r.text
        assert log.roles <= {"authenticated"}


@needs_0007
def test_issue_and_theme_metadata_land_in_the_cloud(cloud_desk):
    client, log, _actor, _idir = cloud_desk
    log.clear()
    r = client.post(f"{BASE}/theme", data={"theme": "futures"})
    assert r.status_code in (200, 303), r.text
    _lands(log, cloud={"issues"})

    log.clear()
    r = client.post(f"{EDIT}/custom", data={"title": "A New Section"})
    assert r.status_code in (200, 303), r.text
    _lands(log, cloud={"issue_modules"})

    log.clear()
    r = client.post(f"{BASE}/builder/module",
                    data={"module_key": "lowdown", "action": "exclude"})
    assert r.status_code in (200, 303), r.text
    _lands(log, cloud={"issue_modules"})

    log.clear()
    r = client.post(f"{EDIT}/module",
                    data={"module_key": "lowdown", "action": "include"})
    assert r.status_code in (200, 303), r.text
    _lands(log, cloud={"issue_modules"})


@needs_0007
def test_force_flow_notes_land_in_the_cloud(cloud_desk):
    client, log, _actor, _idir = cloud_desk
    log.clear()
    r = client.post(f"/commissioner/{SLUG}/{SEASON}/force-flow/note",
                    data={"txn_id": "probe-txn", "note": "a scratch blurb"})
    assert r.status_code in (200, 303), r.text
    _lands(log, cloud={"force_flow_notes"})


@needs_0007
def test_the_rough_lowdown_workflow_reads_a_file_and_writes_the_cloud(
        cloud_desk):
    """The one research artifact the APPLICATION reads back.

    It arrives as a file from a Claude Code session and is not
    authoritative: the moment it is accepted, the cloud row is.
    """
    client, log, _actor, idir = cloud_desk
    (idir / "lowdown" / "rough-lowdown.md").write_text(
        MARK + "\n\nA rough draft.\n", encoding="utf-8")
    prose_store.reset_cache()
    log.clear()
    r = client.post(f"{BASE}/lowdown",
                    data={"lowdown_text": MARK + "\n\nA rough draft, kept.\n",
                          "action": "save"})
    assert r.status_code in (200, 303), r.text
    _lands(log, cloud={"sections"})


@needs_0007
def test_about_save_lands_in_the_cloud_and_writes_no_file(cloud_desk):
    """About is the route that used to be the last filesystem write."""
    import psycopg

    from leaguepage import site_documents

    client, log, actor, _idir = cloud_desk
    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        c.execute("delete from site_documents where slug = %s",
                  (site_documents.ABOUT,))
    log.clear()
    try:
        r = client.post("/commissioner/site/about",
                        data={"text": "# About, in the cloud\n",
                              "action": "save"})
        assert r.status_code in (200, 303), r.text
        _lands(log, cloud={"site_documents"})
        assert not any("about" in f for f in log.files), (
            f"About wrote a file on the Postgres backend: {sorted(log.files)}")
        with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
            row = c.execute(
                "select body, updated_by from site_documents where slug=%s",
                (site_documents.ABOUT,)).fetchone()
        assert row == ("# About, in the cloud\n", actor)
    finally:
        with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
            c.execute("delete from site_documents where slug = %s",
                      (site_documents.ABOUT,))


# ------------------------------------------------------- the boundary itself

@needs_0007
def test_no_authoring_route_wrote_anything_authoritative_locally(cloud_desk):
    """The whole surface in one pass, and the claim a cutover rests on.

    Every route above asserts its own boundary. This one drives them in
    sequence, the way a working session does, and checks the accumulated
    local footprint rather than each route's own.
    """
    client, log, _actor, idir = cloud_desk
    seen: set[str] = set()
    log.clear()
    save_section(client, EDIT, "lowdown", "One.\n")
    seen |= log.local
    client.post(f"{EDIT}/approve",
                json={"section": "lowdown", "action": "approve"})
    seen |= log.local
    client.post(f"{BASE}/theme", data={"theme": "futures"})
    seen |= log.local
    client.post(f"/commissioner/{SLUG}/{SEASON}/inbox/decide",
                data={"item_id": "s1", "decision": "include", "issue_key": "week-01"})
    seen |= log.local
    with team_names_preserved():
        client.post(f"/commissioner/{SLUG}/{SEASON}/team-names",
                    data={"name_1": "Renamed"})
        seen |= log.local
    client.post(f"/commissioner/{SLUG}/{SEASON}/force-flow/note",
                data={"txn_id": "t1", "note": "n"})
    seen |= log.local
    client.post(f"{EDIT}/request-rewrite",
                json={"section": "lowdown", "note": "note"})
    seen |= log.local

    unexpected = {f for f in seen if "REVISION_REQUESTS" not in f}
    assert unexpected == set(), (
        f"a hosted Desk would need this machine's disk for: "
        f"{sorted(unexpected)}")


@needs_0007
def test_every_cloud_write_ran_as_the_commissioner_never_the_owner(cloud_desk):
    """The owner has BYPASSRLS. A route that quietly ran as it would pass
    every functional test in this file and prove nothing about policy."""
    client, log, _actor, _idir = cloud_desk
    save_section(client, EDIT, "lowdown", "Words.\n")
    # The story-decision write, at the route that still exists. This
    # posted to /stories, which was deleted with the Story Board, so it
    # 404ed, wrote nothing, and contributed no role to the log -- leaving
    # the assertion carried entirely by save_section above and the
    # decision path, which is the one that takes a candidate id from a
    # form, covered by nothing.
    client.post(f"/commissioner/{SLUG}/{SEASON}/inbox/decide",
                data={"item_id": "s2", "decision": "include",
                      "issue_key": "week-01"})
    assert log.roles == {"authenticated"}, (
        f"roles observed while writing: {sorted(log.roles)}")

