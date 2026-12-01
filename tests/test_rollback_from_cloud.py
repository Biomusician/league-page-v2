"""Coming back from the cloud, proved rather than promised.

"Rolling back is just unsetting LEAGUEPAGE_PROSE_BACKEND" is true only for
as long as nothing has been written in the cloud. The moment he saves one
section on a hosted Desk, unsetting the variable stops being a rollback and
becomes losing that section.

So the real question is whether cloud state can be written back into the
shape this machine reads, losslessly. `scripts/export_editorial_state.py`
does it and checks itself; this file drives it with the two things a
self-check cannot cover:

  About    `site_documents.about` is a ROW in the cloud and a FILE here.
           It is the only piece of state whose shape differs between the
           two sides, which makes it the one a rollback drops silently.
           The live table is usually empty, so the export's own verify
           passes without ever exercising the path. Here a row is planted
           first.

  the site A restored tree that has every row and still does not build is
           not a rollback. The public site is built from the restored
           state with the FILESYSTEM backend and compared, file for file,
           against the site the cloud produces.

A rollback is three steps, not one, and the site build is what makes that
visible rather than a footnote:

  1. scripts/export_editorial_state.py   the authored state
  2. scripts/import_archive.py           the newsletter index, from git
  3. scripts/sync.py                     the Sleeper cache

Steps 2 and 3 rebuild DERIVED data that the cloud deliberately does not
carry. Skip 2 and 77 archive pages are missing; skip 3 and 22 team pages
are. Neither is a loss -- both sources still exist -- but a rollback
procedure that omitted them would look like data loss on the day.

Nothing here writes to the real `data/`, `editorial/` or `published/`; the
exporter refuses those paths outright and this uses tmp_path anyway.

Live, opt-in with LEAGUEPAGE_TEST_DATABASE_URL.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import sys
from pathlib import Path

import pytest

import leaguepage.config as cfg
import leaguepage.issue_builder as ib
from leaguepage import prose_store, settings, site_documents
from leaguepage.storage import Storage

LIVE = os.environ.get("LEAGUEPAGE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not LIVE, reason="live opt-in not set")

REPO = Path(__file__).resolve().parent.parent
DB = REPO / "data" / "league.sqlite3"
BODY = "# About\n\nRestored from the cloud: marmoset tessellation.\n"


def _exporter():
    sys.path.insert(0, str(REPO / "scripts"))
    spec = importlib.util.spec_from_file_location(
        "_export_editorial_state", REPO / "scripts" / "export_editorial_state.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _applied() -> bool:
    import psycopg

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        return c.execute(
            "select to_regclass('public.site_documents') is not null"
        ).fetchone()[0]


needs_0007 = pytest.mark.skipif(
    LIVE is not None and not _applied(),
    reason="migration 0007 has not been applied to this database yet")


@pytest.fixture
def selecting_postgres(monkeypatch):
    real_get = settings.get

    def get(name, default=None):
        if name == prose_store.BACKEND_SETTING:
            return prose_store.POSTGRES
        if name == "DATABASE_URL":
            return LIVE
        return real_get(name, default)

    monkeypatch.setattr(settings, "get", get)
    prose_store.reset_cache()
    yield
    prose_store.reset_cache()


@pytest.fixture
def about_row():
    """An About row for the length of the test, and gone afterwards."""
    import psycopg

    with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
        c.execute("delete from site_documents where slug=%s",
                  (site_documents.ABOUT,))
        c.execute("insert into site_documents (slug, body, updated_by) "
                  "values (%s,%s,%s)",
                  (site_documents.ABOUT, BODY, "rollback@example.invalid"))
    try:
        yield BODY
    finally:
        with psycopg.connect(LIVE, connect_timeout=30, autocommit=True) as c:
            c.execute("delete from site_documents where slug=%s",
                      (site_documents.ABOUT,))


# The Sleeper cache is not in the cloud and is not meant to be: it is a
# synced copy of somebody else's data, rebuilt by `scripts/sync.py`. A real
# rollback runs that. The suite is not allowed to make a network call, so
# the rows are copied from this machine's own cache instead, which is the
# same rows the same sync would fetch.
SLEEPER_TABLES = ("leagues", "league_users", "rosters", "matchups", "drafts",
                  "draft_picks", "brackets", "players", "transactions", "meta",
                  "sync_snapshots")


def _resync(db_path) -> int:
    """Stand in for `scripts/sync.py`, without the network."""
    import sqlite3

    copied = 0
    source = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        with Storage(db_path) as s:
            for table in SLEEPER_TABLES:
                cols = [r[1] for r in s._conn.execute(
                    f"PRAGMA table_info({table})").fetchall()]
                if not cols:
                    continue
                rows = source.execute(
                    f"SELECT {', '.join(cols)} FROM {table}").fetchall()
                if not rows:
                    continue
                s._conn.executemany(
                    f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) "
                    f"VALUES ({', '.join('?' for _ in cols)})", rows)
                copied += len(rows)
            s._conn.commit()
    finally:
        source.close()
    return copied



# ------------------------------------------------------ the export itself

@needs_0007
def test_the_export_verifies_itself_against_the_cloud(tmp_path,
                                                      selecting_postgres):
    mod = _exporter()
    result = mod.export_all(tmp_path / "restored")
    assert mod.verify(result) == []
    assert sum(result["tables"].values()) + result["prose"] == 842, (
        f"expected 842 pieces of editorial state, got "
        f"{sum(result['tables'].values())} rows + {result['prose']} prose")


@needs_0007
def test_about_comes_back_as_a_file(tmp_path, selecting_postgres, about_row):
    """The shape change, which is the part a rollback loses silently."""
    mod = _exporter()
    result = mod.export_all(tmp_path / "restored")

    path = site_documents.path_for(site_documents.ABOUT, result["editorial"])
    assert path.exists(), (
        "site_documents/about did not become editorial/site/about.md, so a "
        "rollback would lose the About page")
    assert path.read_text(encoding="utf-8") == BODY
    assert result["site_documents"] == ["site/about.md"]
    assert mod.verify(result) == []


@needs_0007
def test_the_restored_tree_reads_back_as_the_about_page(tmp_path, monkeypatch,
                                                        selecting_postgres,
                                                        about_row):
    """Not just present: read by the code that renders the page."""
    mod = _exporter()
    result = mod.export_all(tmp_path / "restored")

    monkeypatch.setattr(settings, "get", lambda n, d=None: (
        prose_store.FILESYSTEM if n == prose_store.BACKEND_SETTING else None))
    monkeypatch.setattr(ib, "EDITORIAL_DIR", result["editorial"])
    prose_store.reset_cache()
    assert site_documents.read(site_documents.ABOUT) == BODY


@needs_0007
def test_the_exporter_refuses_to_write_over_the_real_state(tmp_path,
                                                           selecting_postgres):
    """A rollback tool pointed at live state is how a rollback becomes an
    incident. The destination is checked, not trusted."""
    mod = _exporter()
    for target in (REPO / "data", REPO / "editorial", REPO / "published",
                   REPO / "editorial" / "2026"):
        with pytest.raises(SystemExit) as exc:
            mod.export_all(target)
        assert "refusing" in str(exc.value)

    (tmp_path / "occupied").mkdir()
    (tmp_path / "occupied" / "something.txt").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        mod.export_all(tmp_path / "occupied")
    assert "not empty" in str(exc.value)


# --------------------------------------- and the site the rollback produces

@needs_0007
def test_the_restored_state_builds_the_same_public_site(tmp_path, monkeypatch,
                                                        selecting_postgres,
                                                        about_row):
    """The claim that matters on the day.

    Every row present is not a rollback if the paper no longer builds. So:
    build the site from the cloud, roll back, build it again from the
    restored files with the filesystem backend, and compare byte for byte.

    One step is needed in between and it is worth being exact about why.
    `archive_issues` is the searchable index of the historical newsletters
    in `archive/`, which are git-tracked source data. The cloud does not
    carry it and should not: it is derived from files that are already in
    the repository, and copying a derived index into the authoritative
    store is how two sources of truth get created. Rebuilding it is one
    command, `scripts/import_archive.py`, and a rollback that did not run
    it would be missing 77 archive pages.

    So this runs it, which turns "recomputable" from a claim into a step
    with a result. If the index could NOT be rebuilt from git-tracked
    files, that would be a genuine cutover blocker and this test would be
    the thing that said so.
    """
    from leaguepage.archive import index_archive
    from leaguepage.site_build import build_site

    mod = _exporter()
    result = mod.export_all(tmp_path / "restored")

    with Storage(result["db"]) as s:
        indexed = index_archive(s)
    assert len(indexed) > 50, (
        f"the archive index rebuilt only {len(indexed)} newsletter(s) from "
        f"git-tracked files; a rollback would be missing archive pages")

    restored = _resync(result["db"])
    assert restored > 10000, (
        f"only {restored} Sleeper rows were restored; the team pages are "
        f"built from these and would be missing")

    def fingerprint(out: Path) -> dict:
        return {p.relative_to(out).as_posix():
                hashlib.sha256(p.read_bytes()).hexdigest()[:16]
                for p in sorted(out.rglob("*")) if p.is_file()}

    monkeypatch.setattr(cfg, "PUBLISHED_DIR", REPO / "published")

    cloud_out = tmp_path / "from-cloud"
    with Storage(DB) as s:
        build_site(s, out_dir=cloud_out, editorial_dir=ib.EDITORIAL_DIR)
    cloud_files = fingerprint(cloud_out)

    # Now the rollback: filesystem backend, restored tree, restored database.
    real_get = settings.get
    monkeypatch.setattr(settings, "get", lambda n, d=None: (
        prose_store.FILESYSTEM if n == prose_store.BACKEND_SETTING
        else real_get(n, d)))
    prose_store.reset_cache()

    local_out = tmp_path / "from-restored"
    with Storage(result["db"]) as s:
        build_site(s, out_dir=local_out, editorial_dir=result["editorial"])
    local_files = fingerprint(local_out)

    missing = sorted(set(cloud_files) - set(local_files))
    extra = sorted(set(local_files) - set(cloud_files))
    assert not missing, (
        f"the rollback lost {len(missing)} page(s): {missing[:5]}")
    assert not extra, f"the rollback invented {len(extra)} page(s): {extra[:5]}"
    assert len(cloud_files) > 100, "too few pages built to mean anything"

    # What differs after a rollback, and the exact claim about it.
    #
    # `archive_issues.issue_id` is an autoincrementing integer and the
    # public URL is built from it, so `/disco/archive/a1/` is an
    # INSERTION-ORDER address. Re-indexing `archive/**/*.md` produces the
    # same 55 newsletters with the same bodies and gives them different
    # numbers: the live database's order is the order they were added over
    # months, a fresh scan's is the directory's. Detail pages swap places
    # and the pages that LIST them list them in a different order.
    #
    # Nothing is lost. Two checks say so precisely rather than by excluding
    # the pages that would have failed:
    #
    #   detail pages   the same MULTISET of page contents, so every
    #                  newsletter came back byte for byte and only its
    #                  address moved
    #   every other    byte-identical once archive ids are normalised, and
    #                  where order also moved, the same SET of lines
    #
    # Not a cutover defect either: rebuilding the local database from
    # `archive/` does this today. Reported in docs/CUTOVER.md and pinned by
    # the test after this one.
    import re as _re

    def normalise(text: str) -> str:
        return _re.sub(r"archive/a\d+", "archive/aN", text)

    detail = lambda rel: _re.search(r"/archive/a\d+/", rel) is not None  # noqa: E731

    cloud_detail = sorted(normalise((cloud_out / k).read_text(encoding="utf-8"))
                          for k in cloud_files if detail(k))
    local_detail = sorted(normalise((local_out / k).read_text(encoding="utf-8"))
                          for k in local_files if detail(k))
    assert len(cloud_detail) > 50, "no archive pages were built"
    assert cloud_detail == local_detail, (
        "the archive did not come back: the newsletters themselves differ, "
        "which would be a loss rather than a renumbering")

    unexplained = {}
    for rel in sorted(k for k in set(cloud_files) & set(local_files)
                      if cloud_files[k] != local_files[k] and not detail(k)):
        left = normalise((cloud_out / rel).read_text(encoding="utf-8"))
        right = normalise((local_out / rel).read_text(encoding="utf-8"))
        if left == right:
            continue                       # only the ids moved
        if sorted(left.splitlines()) == sorted(right.splitlines()):
            continue                       # the ids and their order moved
        unexplained[rel] = [line for line in left.splitlines()
                            if line not in right.splitlines()][:3]
    assert unexplained == {}, (
        f"{len(unexplained)} page(s) differ after a rollback for reasons "
        f"that are not the archive renumbering: {unexplained}")


@needs_0007
def test_archive_permalinks_are_assignment_order_and_move_on_a_reindex():
    """A finding, pinned so it cannot be rediscovered as a surprise.

    `archive_issues.issue_id` is an autoincrementing integer and the public
    URL is built from it, so re-indexing the same files renumbers the
    archive. Every newsletter survives; the address each one lives at does
    not.

    This asserts the CURRENT behaviour rather than the desired behaviour,
    because making the id stable changes public URLs and that is
    Jonathan's decision, not a test's. If he makes it stable, this test
    fails and that is the correct way to find out.
    """
    import sqlite3
    import tempfile

    from leaguepage.archive import index_archive

    live = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    before = {r[0]: r[1] for r in live.execute(
        "SELECT issue_id, source_path FROM archive_issues")}
    live.close()
    assert before, "no archive rows to compare"

    with tempfile.TemporaryDirectory() as tmp:
        with Storage(Path(tmp) / "fresh.sqlite3") as s:
            index_archive(s)
            after = {r[0]: r[1] for r in s._conn.execute(
                "SELECT issue_id, source_path FROM archive_issues")}

    assert set(before.values()) == set(after.values()), (
        "re-indexing lost or invented a newsletter, which would be a real "
        "loss rather than a renumbering")
    moved = {i: (before[i], after.get(i)) for i in before
             if after.get(i) != before[i]}
    assert moved, (
        "archive ids are stable now. If that was deliberate, delete this "
        "test and the note in docs/CUTOVER.md")
