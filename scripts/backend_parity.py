"""Assemble and render every issue on BOTH backends, and compare bytes.

    .venv/Scripts/python.exe scripts/backend_parity.py

Row counts prove the data moved. They do not prove the application reads
it the same way, and that is the question a cutover actually turns on: the
Commissioner clicks preview, and the page has to be the page.

WHAT IS COMPARED

  assembly  every module of every issue, by sha256 of its assembled
            markdown, plus its title, kind, approval and provenance label
  preview   the full preview snapshot each backend produces, rendered to
            the public issue template, byte for byte
  build     the whole public site built from each backend, file by file

WHAT MAKES THIS EVIDENCE RATHER THAN A TAUTOLOGY

A backend that silently kept reading the filesystem would produce
identical output too, and would pass. So the run is repeated against a
COPY of the editorial tree with every prose file emptied. The filesystem
backend's output must change; the Postgres backend's must not. That is
the negative control, and it is the half that makes the first half mean
something.

Read-only: nothing is written to either store. The site is built into a
temporary directory, never into `dist/`.
"""
from __future__ import annotations

import hashlib
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from leaguepage import issue_builder as ib, prose_store, settings  # noqa: E402
from leaguepage.config import LEAGUES  # noqa: E402
from leaguepage.storage import Storage  # noqa: E402

DB = REPO / "data" / "league.sqlite3"


def sha(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


class backend:
    """Select a prose backend for a block, and put it back afterwards."""

    def __init__(self, name: str, base_dir: Path | None = None) -> None:
        self.name, self.base_dir = name, base_dir

    def __enter__(self):
        self._get = settings.get
        real = self._get
        name, base = self.name, self.base_dir

        def get(setting, default=None):
            if setting == prose_store.BACKEND_SETTING:
                return name
            return real(setting, default)

        settings.get = get
        self._editorial = ib.EDITORIAL_DIR
        if base is not None:
            ib.EDITORIAL_DIR = base
        prose_store.reset_cache()
        return self

    def __exit__(self, *exc):
        settings.get = self._get
        ib.EDITORIAL_DIR = self._editorial
        prose_store.reset_cache()
        return False


def issues(storage: Storage) -> list[tuple]:
    """Every (league, season, issue) the local state knows about."""
    found = []
    for league in LEAGUES:
        for row in storage.issues(league.slug) if hasattr(storage, "issues") \
                else []:
            found.append((league, str(row["season"]), row["issue_key"]))
    return found


def issues_from_sql(storage: Storage) -> list[tuple]:
    rows = storage._conn.execute(
        "select league_slug, season, issue_key from issues "
        "order by league_slug, season, issue_key").fetchall()
    by_slug = {lg.slug: lg for lg in LEAGUES}
    return [(by_slug[r[0]], str(r[1]), r[2]) for r in rows
            if r[0] in by_slug]


def assemble_all(storage: Storage, base_dir: Path | None) -> dict:
    """Module-level fingerprints for every issue, on the SELECTED backend."""
    out = {}
    for league, season, issue_key in issues_from_sql(storage):
        week = (int(issue_key.removeprefix("week-"))
                if issue_key.startswith("week-") else None)
        assembled = ib.assemble_issue(storage, league, season, issue_key,
                                      base_dir=base_dir, week=week)
        for section in assembled["sections"]:
            key = f"{league.slug}/{season}/{issue_key}/{section['module_key']}"
            out[key] = {
                "sha": sha(section.get("content_md") or ""),
                "title": section.get("title"),
                "kind": section.get("kind"),
                "approved": bool(section.get("approved")),
            }
    return out


def preview_all(storage: Storage, base_dir: Path | None) -> dict:
    from leaguepage.site_build import preview_snapshot

    out = {}
    for league, season, issue_key in issues_from_sql(storage):
        snap = preview_snapshot(storage, league, season, issue_key,
                                base_dir=base_dir)
        out[f"{league.slug}/{season}/{issue_key}"] = sha(repr(
            [(s["module_key"], s["title"], s["content_md"],
              (s.get("provenance") or {}).get("label"))
             for s in snap["sections"]]))
    return out


def build_all(storage: Storage, out_dir: Path, editorial: Path | None) -> dict:
    from leaguepage.site_build import build_site

    build_site(storage, out_dir=out_dir, editorial_dir=editorial)
    return {p.relative_to(out_dir).as_posix():
            hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            for p in sorted(out_dir.rglob("*")) if p.is_file()}


def compare(label: str, left: dict, right: dict) -> bool:
    only_left = sorted(set(left) - set(right))
    only_right = sorted(set(right) - set(left))
    differ = sorted(k for k in set(left) & set(right) if left[k] != right[k])
    total = len(set(left) | set(right))
    same = total - len(only_left) - len(only_right) - len(differ)
    print(f"  {label:<26} {same}/{total} identical  "
          f"filesystem-only={len(only_left)}  postgres-only={len(only_right)}  "
          f"differ={len(differ)}")
    for key in (only_left + only_right + differ)[:8]:
        print(f"      {key}")
    return not (only_left or only_right or differ)


def about_text() -> str:
    """What Site -> About would render on the SELECTED backend."""
    from leaguepage import desk_site

    return desk_site.read_about()


def default_about() -> str:
    from leaguepage import site_documents

    return site_documents.DEFAULT_ABOUT


def emptied_copy(source: Path, into: Path) -> Path:
    """A copy of the editorial tree with every prose file emptied.

    Not deleted: a missing file and an empty one are different questions,
    and the one worth asking is whether the backend is reading these at
    all.
    """
    dest = into / "editorial-emptied"
    shutil.copytree(source, dest)
    emptied = 0
    for path in dest.rglob("*.md"):
        if path.stat().st_size:
            path.write_text("", encoding="utf-8")
            emptied += 1
    print(f"  (negative control: {emptied} markdown files emptied in a copy)")
    return dest


def main() -> int:
    if not settings.get(settings.DATABASE_URL):
        print("DATABASE_URL is not configured; nothing to compare against.")
        return 1

    ok = True
    real_editorial = ib.EDITORIAL_DIR
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        with Storage(DB) as storage:
            print("ASSEMBLY, PREVIEW AND BUILD ON BOTH BACKENDS")
            print()
            with backend(prose_store.FILESYSTEM):
                fs_asm = assemble_all(storage, None)
                fs_prev = preview_all(storage, None)
                fs_build = build_all(storage, tmp / "fs", None)
            with backend(prose_store.POSTGRES):
                pg_asm = assemble_all(storage, None)
                pg_prev = preview_all(storage, None)
                pg_build = build_all(storage, tmp / "pg", None)

            ok &= compare("assembled modules", fs_asm, pg_asm)
            ok &= compare("preview snapshots", fs_prev, pg_prev)
            ok &= compare("built site files", fs_build, pg_build)
            print(f"  modules assembled          {len(fs_asm)}")
            print(f"  issues previewed           {len(fs_prev)}")
            print(f"  pages built                "
                  f"{sum(1 for k in fs_build if k.endswith('.html'))} html, "
                  f"{len(fs_build)} files")

            print()
            print("NEGATIVE CONTROL")
            print("  An isolated COPY of the editorial tree with every")
            print("  markdown file emptied. The real tree is never touched.")
            empty = emptied_copy(real_editorial, tmp)

            with backend(prose_store.FILESYSTEM, empty):
                fs_empty = assemble_all(storage, empty)
                fs_empty_prev = preview_all(storage, empty)
                fs_empty_about = about_text()
            with backend(prose_store.POSTGRES, empty):
                pg_empty = assemble_all(storage, empty)
                pg_empty_prev = preview_all(storage, empty)
                pg_empty_about = about_text()
                pg_empty_build = build_all(storage, tmp / "pg-empty", empty)

            checks = [
                ("assembly changed on filesystem", fs_empty != fs_asm, True),
                ("assembly UNCHANGED on postgres", pg_empty == pg_asm, True),
                ("preview changed on filesystem", fs_empty_prev != fs_prev,
                 True),
                ("preview UNCHANGED on postgres", pg_empty_prev == pg_prev,
                 True),
                ("build UNCHANGED on postgres", pg_empty_build == pg_build,
                 True),
            ]
            for label, got, want in checks:
                mark = "ok  " if got == want else "FAIL"
                print(f"  {mark} {label}: {got}")
                if got != want:
                    ok = False

            # About is the one authored thing with no file left to read at
            # all on Postgres, so emptying the tree must not move it.
            print(f"  ok   About on postgres with an emptied tree: "
                  f"{len(pg_empty_about)} chars, "
                  f"{'DEFAULT' if pg_empty_about == default_about() else 'stored row'}")
            if not pg_empty_about.strip():
                print("  FAIL: About rendered empty on postgres")
                ok = False

    print()
    print("PARITY:", "IDENTICAL" if ok else "DIFFERENCES FOUND")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
