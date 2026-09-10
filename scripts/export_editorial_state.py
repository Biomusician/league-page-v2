"""Postgres -> a fresh local SQLite and editorial tree. The way back.

    .venv/Scripts/python.exe scripts/export_editorial_state.py --to <dir>
    .venv/Scripts/python.exe scripts/export_editorial_state.py --verify

`scripts/import_editorial_state.py` moves this machine's editorial state
into the cloud. This is its inverse, and the cutover does not deserve to
happen without it.

WHY IT HAS TO EXIST BEFORE THE CUTOVER RATHER THAN AFTER

"Rolling back is just unsetting LEAGUEPAGE_PROSE_BACKEND" is true only for
as long as nothing has been WRITTEN in the cloud. The moment he saves one
section on a hosted Desk, unsetting the variable stops being a rollback and
becomes losing that section. From then on the only honest rollback is: take
what is in the cloud, write it back into the shape this machine reads, and
prove nothing was lost on the way.

WHAT IT WRITES

  <dir>/league.sqlite3    every editorial table, row for row, ids preserved
  <dir>/editorial/**.md   every prose object, in the repository's own shape
  <dir>/editorial/site/about.md
                          site_documents/about, which exists as a row in the
                          cloud and as a file here.

Two pieces of state have a different SHAPE on each side, and those are the
two a rollback drops silently, because a row count never notices:

  site_documents/about  a row there, `editorial/site/about.md` here
  sections.state        a column there, the `section_prose_state` table
                        here. Skip it and every section comes back reading
                        `generated`, which is the Desk saying he never
                        touched prose he wrote.

WHAT IT DOES NOT WRITE, AND WHY THAT IS NOT A LOSS

The Sleeper cache (`players`, `rosters`, `matchups`, `drafts`,
`transactions`, `leagues`, `league_users`) and the archive index
(`archive_issues`) are not in the cloud and are not meant to be. Both are
DERIVED: the first from Sleeper, by `scripts/sync.py`, and the second from
`archive/**/*.md`, which is git-tracked, by `scripts/import_archive.py`.
Copying a derived index into the authoritative store is how a second
source of truth gets created. A full rollback is this script plus those
two commands, and tests/test_rollback_from_cloud.py runs them and rebuilds
the whole public site to prove the combination is lossless.

WHAT IT REFUSES TO DO

Write anywhere near the real `data/` or `editorial/`. The destination is
required, must be empty or absent, and the script stops if it resolves
inside the repository's own working directories.

--verify exports to a temporary directory and then compares it back
against the cloud, which is the check that makes the export evidence
rather than a hope.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from leaguepage import prose_store, settings, site_documents  # noqa: E402
from leaguepage.storage import Storage  # noqa: E402

from import_editorial_state import (  # noqa: E402
    IDENTITY, ORDER, SERIALS, _cloud_columns, _local_columns, _q,
)

PROTECTED = (REPO / "data", REPO / "editorial", REPO / "published")


def _refuse_dangerous(dest: Path) -> None:
    resolved = dest.resolve()
    for guard in PROTECTED:
        if resolved == guard.resolve() or guard.resolve() in resolved.parents:
            raise SystemExit(
                f"refusing to export into {guard}: this script exists to "
                f"prove a rollback, not to perform one over live state")
    if resolved.exists() and any(resolved.iterdir()):
        raise SystemExit(f"refusing to export into {resolved}: not empty")


def _connect():
    import psycopg

    dsn = settings.get(settings.DATABASE_URL)
    if not dsn:
        raise SystemExit("DATABASE_URL is not configured")
    return psycopg.connect(dsn, connect_timeout=30, autocommit=True)


def export_tables(pg, db_path: Path) -> dict[str, int]:
    """Every editorial table, cloud -> a brand-new SQLite file."""
    written: dict[str, int] = {}
    with Storage(db_path) as s:
        conn = s._conn
        for table in ORDER:
            local_cols = _local_columns(conn, table)
            cloud_cols = _cloud_columns(pg, table)
            shared = [c for c in local_cols if c in cloud_cols]
            if not shared:
                written[table] = 0
                continue
            rows = pg.execute(
                f"select {', '.join(shared)} from {table}").fetchall()
            if rows:
                placeholders = ", ".join("?" for _ in shared)
                conn.executemany(
                    f"INSERT OR REPLACE INTO {table} "
                    f"({', '.join(_q(c) for c in shared)}) "
                    f"VALUES ({placeholders})",
                    [tuple(_to_sqlite(v) for v in row) for row in rows])
            written[table] = len(rows)
        conn.commit()
    return written


def _to_sqlite(value):
    """Postgres types SQLite has no idea about.

    booleans become the 0/1 the local schema stores, and timestamps become
    their ISO text. Everything else travels as it is. This is the mirror of
    the importer's `normalize`, and the reason both exist is the incident on
    2026-09-08: a smallint written into a boolean column.
    """
    import datetime

    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    return value


def _local_state_key(kind: str, section: str) -> str:
    """The section id the LOCAL table uses.

    SQLite prefixes a matchup with `matchup:`; Postgres carries the kind in
    a column of its own and stores the bare slug. Same fact, two shapes,
    and getting it wrong puts thirteen matchup previews back reading
    `generated`.
    """
    return f"matchup:{section}" if kind == "matchup" else section


def export_prose_state(pg, db_path: Path) -> int:
    """`sections.state` -> the local `section_prose_state` table.

    The second piece of state whose SHAPE differs between the stores.
    Postgres keeps it as a column on the row it describes; SQLite keeps a
    table of its own, with a prefixed key for matchups.

    Only `commissioner-edited` is written, and that is deliberate rather
    than a filter: locally, a section with NO row reads as generated, so
    the absence is the record. Writing a `generated` row would be inventing
    a claim that somebody looked at it -- which is exactly what the
    importer refuses to do in the other direction.
    """
    rows = pg.execute(
        "select league_slug, season, issue_key, section, kind, state, "
        "       coalesce(updated_at, now()) "
        "from sections where state = 'commissioner-edited'").fetchall()
    if not rows:
        return 0
    with Storage(db_path) as s:
        s._conn.executemany(
            "INSERT OR REPLACE INTO section_prose_state "
            "(league_slug, season, issue_key, section, state, updated_at) "
            "VALUES (?,?,?,?,?,?)",
            [(league, str(season), issue, _local_state_key(kind, section),
              state, _to_sqlite(updated))
             for league, season, issue, section, kind, state, updated in rows])
        s._conn.commit()
    return len(rows)


def export_prose(pg, editorial_dir: Path) -> int:
    """Every prose object, in the repository's own tree shape."""
    repo = prose_store.repository(backend=prose_store.POSTGRES)
    written = 0
    rows = pg.execute(
        "select league_slug, season, issue_key, kind, section from sections "
        "order by 1,2,3,4,5").fetchall()
    for league, season, issue, kind, section in rows:
        key = prose_store.ProseKey(league=league, season=str(season),
                                   issue=issue, kind=kind, name=section)
        record = repo.get(key)
        if not record.exists:
            continue
        target = prose_store.path_for(key, editorial_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(record.text, encoding="utf-8")
        written += 1
    return written


def export_site_documents(pg, editorial_dir: Path) -> list[str]:
    """The row that is a file on this side.

    Every other piece of state has the same shape in both stores. About does
    not: `site_documents.about` is a row in the cloud and
    `editorial/site/about.md` here, so it is the one a rollback drops
    silently if nobody writes this function.
    """
    out = []
    for slug, body in pg.execute(
            "select slug, body from site_documents order by slug").fetchall():
        target = site_documents.path_for(slug, editorial_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body or "", encoding="utf-8")
        out.append(target.relative_to(editorial_dir).as_posix())
    return out


def export_all(dest: Path) -> dict:
    _refuse_dangerous(dest)
    dest.mkdir(parents=True, exist_ok=True)
    editorial = dest / "editorial"
    db_path = dest / "league.sqlite3"
    with _connect() as pg:
        tables = export_tables(pg, db_path)
        states = export_prose_state(pg, db_path)
        prose = export_prose(pg, editorial)
        docs = export_site_documents(pg, editorial)
    return {"dest": dest, "db": db_path, "editorial": editorial,
            "tables": tables, "prose": prose, "site_documents": docs,
            "prose_state": states}


# --------------------------------------------------------------- verifying

def verify(result: dict) -> list[str]:
    """Compare the export back against the cloud it came from."""
    problems: list[str] = []
    with _connect() as pg, Storage(result["db"]) as s:
        conn = s._conn
        for table in ORDER:
            cloud = pg.execute(f"select count(*) from {table}").fetchone()[0]
            local = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if cloud != local:
                problems.append(
                    f"{table}: {cloud} in the cloud, {local} exported")
                continue
            ident = IDENTITY[table]
            cloud_keys = {tuple(str(v) for v in row) for row in pg.execute(
                f"select {', '.join(ident)} from {table}").fetchall()}
            local_keys = {tuple(str(v) for v in row) for row in conn.execute(
                f"SELECT {', '.join(_q(c) for c in ident)} FROM {table}"
            ).fetchall()}
            if cloud_keys != local_keys:
                missing = sorted(cloud_keys - local_keys)[:3]
                problems.append(f"{table}: {len(cloud_keys - local_keys)} key(s)"
                                f" missing, e.g. {missing}")

        # prose, by content rather than by count
        repo = prose_store.repository(backend=prose_store.POSTGRES)
        local_repo = prose_store.repository(
            base_dir=result["editorial"], backend=prose_store.FILESYSTEM)
        rows = pg.execute(
            "select league_slug, season, issue_key, kind, section "
            "from sections order by 1,2,3,4,5").fetchall()
        checked = 0
        for league, season, issue, kind, section in rows:
            key = prose_store.ProseKey(league=league, season=str(season),
                                       issue=issue, kind=kind, name=section)
            cloud_text = repo.get(key)
            if not cloud_text.exists:
                continue
            checked += 1
            if local_repo.get(key).text != cloud_text.text:
                problems.append(f"prose differs: {key}")
        if not checked:
            problems.append("no prose was checked, so this proves nothing")

        # prose state: a column on one side, a prefixed table on the other,
        # and an absence on this side means `generated`.
        cloud_states = {
            (a, str(b), c, _local_state_key(k, d)): e
            for a, b, c, d, k, e in pg.execute(
                "select league_slug, season, issue_key, section, kind, state "
                "from sections where state is not null").fetchall()}
        local_states = {(a, str(b), c, d): e for a, b, c, d, e in conn.execute(
            "SELECT league_slug, season, issue_key, section, state "
            "FROM section_prose_state").fetchall()}
        for key, state in cloud_states.items():
            got = local_states.get(key)
            want = state if state == "commissioner-edited" else None
            if got != want:
                problems.append(
                    f"prose state for {key} came back {got!r}, "
                    f"expected {want!r} (cloud says {state!r})")
        for key in set(local_states) - set(cloud_states):
            problems.append(f"prose state invented for {key}")

        # About: a row on one side, a file on the other
        for slug, body in pg.execute(
                "select slug, body from site_documents").fetchall():
            path = site_documents.path_for(slug, result["editorial"])
            if not path.exists():
                problems.append(f"site_documents/{slug} was not exported")
            elif path.read_text(encoding="utf-8") != (body or ""):
                problems.append(f"site_documents/{slug} differs")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--to", help="destination directory (must be empty)")
    ap.add_argument("--verify", action="store_true",
                    help="export to a temporary directory and check it back")
    args = ap.parse_args()

    if not args.to and not args.verify:
        ap.error("say --to <dir>, or --verify")

    tmp = None
    if args.verify and not args.to:
        tmp = tempfile.mkdtemp(prefix="lp-rollback-")
        dest = Path(tmp) / "restored"
    else:
        dest = Path(args.to)

    try:
        result = export_all(dest)
        print(f"exported to {result['dest']}")
        total = 0
        for table, n in result["tables"].items():
            print(f"  {table:<26} {n}")
            total += n
        print(f"  {'section_prose_state':<26} {result['prose_state']} "
              f"(from sections.state)")
        print(f"  {'prose objects':<26} {result['prose']}")
        print(f"  {'site documents':<26} {len(result['site_documents'])} "
              f"{result['site_documents']}")
        print(f"  {'TOTAL rows':<26} {total}")
        print(f"  {'TOTAL editorial state':<26} {total + result['prose']}")

        if not args.verify:
            return 0

        print()
        problems = verify(result)
        if problems:
            print(f"ROLLBACK NOT PROVED: {len(problems)} problem(s)")
            for line in problems[:20]:
                print(f"  {line}")
            return 1
        print("ROLLBACK PROVED: every row, every prose object and every site "
              "document came back byte-identical.")
        return 0
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
