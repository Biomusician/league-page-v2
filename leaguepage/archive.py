"""Index the historical newsletter archive into SQLite.

The archive lives in git as plain text: archive/<league_slug>/<file>.md.
Each file carries a minimal frontmatter block written at export time:

    ---
    league: disco
    season: 2021
    week: 4
    title: 2021 Disco Week 4
    ---
    <issue text>

Files without frontmatter are still indexed — league from the directory name,
season/week guessed from the filename where possible. Re-running is idempotent
(keyed on the repo-relative path).

archive/provenance.json preserves the source-document audit trail (original
Drive title, created/modified timestamps, season-inference confidence and
notes). It is merged into the index but never drives the inference itself —
frontmatter stays authoritative for league/season/week.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from leaguepage.config import ARCHIVE_DIR, REPO_ROOT
from leaguepage.storage import Storage

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_SEASON_RE = re.compile(r"\b(20\d\d)\b")
_WEEK_RE = re.compile(r"week[\s_-]*(\d{1,2})", re.IGNORECASE)
_NOT_SLUG_RE = re.compile(r"[^a-z0-9]+")


def permalink(source_path: str) -> str:
    """The published URL segment for one archived issue.

    These pages used to live at archive/a<issue_id>/, where issue_id is a
    SQLite autoincrement. `data/` is gitignored and a resync is cheap, so
    the ids get reassigned on any rebuild: re-importing today moves 45 of
    the 55 issues, which means a link somebody shared in the group chat
    opens a different newsletter. The repo-relative path is the identity
    the importer already keys on, it is in git, and it makes a readable
    URL, so it is what the URL is built from.

    The pages sit under archive/issue/ because the privacy audit exempts
    imported newsletters from the handle scan -- they are republished
    verbatim -- and that exemption has to name a path segment it cannot
    match by accident. It used to test for "/archive/a".
    """
    stem = source_path.replace("\\", "/").removeprefix("archive/").removesuffix(".md")
    return _NOT_SLUG_RE.sub("-", stem.lower()).strip("-")


def permalink_href(source_path: str) -> str:
    return f"archive/issue/{permalink(source_path)}/index.html"


def legacy_redirects(archive_dir: Path = ARCHIVE_DIR) -> dict[str, str]:
    """old issue_id -> new slug, frozen in git.

    The whole argument for changing these URLs is that the ids came from a
    database that is gitignored and hands out different ones on every
    re-import. Generating the forwarding addresses from that same database
    would mean the first re-import silently writes a different set of
    stubs and the links that actually went out stop resolving. So the map
    is a file, taken once from the database whose numbers were published.
    """
    path = archive_dir / "legacy_urls.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("redirects", {})
    except (OSError, json.JSONDecodeError):
        return {}


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Return ({key: value}, body). Empty dict if no frontmatter block."""
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            meta[key.strip().lower()] = value.strip()
    return meta, text[m.end():]


def load_provenance(archive_dir: Path = ARCHIVE_DIR) -> dict[str, dict]:
    path = archive_dir / "provenance.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("files", {})


def index_file(storage: Storage, path: Path, provenance: dict[str, dict] | None = None) -> dict:
    text = path.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(text)

    league_slug = meta.get("league") or path.parent.name.lower()
    title = meta.get("title") or path.stem.replace("-", " ").replace("_", " ")

    season = meta.get("season")
    if not season:
        m = _SEASON_RE.search(path.stem)
        season = m.group(1) if m else None

    week: int | None = None
    raw_week = meta.get("week")
    if raw_week and raw_week.isdigit():
        week = int(raw_week)
    else:
        m = _WEEK_RE.search(path.stem)
        if m:
            week = int(m.group(1))

    source_path = path.relative_to(REPO_ROOT).as_posix()
    prov = (provenance or {}).get(source_path, {})
    storage.upsert_archive_issue(
        league_slug=league_slug,
        season=season,
        week=week,
        title=title,
        source_path=source_path,
        body=body.strip(),
        doc_created=prov.get("doc_created"),
        doc_modified=prov.get("doc_modified"),
        dating_confidence=prov.get("dating_confidence"),
        dating_note=prov.get("dating_note") or None,
    )
    return {"path": source_path, "league": league_slug, "season": season, "week": week, "title": title}


def index_archive(storage: Storage, archive_dir: Path = ARCHIVE_DIR) -> list[dict]:
    provenance = load_provenance(archive_dir)
    indexed = []
    # Two files whose names differ only in punctuation ("Week 4.md" and
    # "week-4.md") slugify to the same public URL, and the build would
    # write one issue over the other with nothing to show for it.
    seen: dict[str, str] = {}
    for path in sorted(archive_dir.rglob("*.md")):
        rel = path.relative_to(REPO_ROOT).as_posix()
        slug = permalink(rel)
        if slug in seen:
            raise ValueError(
                f"{rel} and {seen[slug]} both publish as archive/issue/{slug}/. "
                "Rename one; two newsletters cannot share an address.")
        seen[slug] = rel
        indexed.append(index_file(storage, path, provenance))
    return indexed
