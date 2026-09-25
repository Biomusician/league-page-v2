"""Structural identity for the issues published before snapshots carried it.

Every snapshot published since 2026-09-24 freezes `teams` (each roster's
public name that day) and `matchups` (each Common Tactical Picture heading
with the two roster ids that played). The eleven files published before
that are immutable and carry neither, so for a while the site read them
by matching their headings against today's names -- correctly only for as
long as nobody renamed a team.

A correction is an editorial act: it says the publication was wrong. The
missing identity is not that; it is a migration. So the structural
identity of those files lives beside them in ONE manifest,
`published/legacy_identity.json`, written once by
`scripts/backfill_legacy_identity.py` from evidence that existed at or
before each publication (the roster pairs Sleeper scheduled that week,
the overrides confirmed before the freeze, the players the capsules name
and who drafted them, the revision chain), and never from today's names.
Each entry is bound to the file's SHA-256, so a file that changes -- which
a published file never does -- loses its entry rather than misapplying it.

The manifest is read at load time and merged into the snapshot IN MEMORY.
The file under `published/` is not touched, the prose is not touched, the
publication date is not touched, and a reader sees no correction. A
snapshot that carries its own `teams` or `matchups` always wins; the
manifest fills only what is absent.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

MANIFEST_NAME = "legacy_identity.json"
VERSION = 1


def manifest_path(published_dir: Path) -> Path:
    return Path(published_dir) / MANIFEST_NAME


def sha256_of(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def entry_key(path: Path, published_dir: Path) -> str:
    """The manifest key for a snapshot file: its path under published/,
    posix-spelled, so the manifest reads the same on every machine."""
    return Path(path).resolve().relative_to(Path(published_dir).resolve()).as_posix()


def load(published_dir: Path) -> dict:
    """The manifest's entries, keyed by `entry_key`; {} when there is none.
    A manifest that cannot be read is an error, not an absence: silently
    reading the legacy files without identity is the state this replaces."""
    path = manifest_path(published_dir)
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if int(data.get("version") or 0) != VERSION:
        raise RuntimeError(f"{path} is version {data.get('version')!r}; this code reads {VERSION}")
    return dict(data.get("entries") or {})


def apply(snapshot: dict, path: Path, entries: dict, *,
          published_dir: Path) -> tuple[dict, str | None]:
    """(the snapshot with its frozen identity filled in, a note or None).

    Returns the same dict when there is nothing to fill: the snapshot has
    its own `teams` and `matchups`, or no entry names this file. Returns
    a COPY with the entry's `teams` and/or `matchups` added when it does.
    The note reports an entry that no longer matches the file, which is
    the one way this can be wrong, and it is never applied.
    """
    key = entry_key(path, published_dir)
    entry = entries.get(key)
    if not entry:
        return snapshot, None
    if entry.get("sha256") != sha256_of(path):
        return snapshot, (f"published/{key}: the legacy identity manifest was written "
                          "for a different version of this file and was not applied; "
                          "re-run scripts/backfill_legacy_identity.py")
    filled = dict(snapshot)
    supplied = False
    for field in ("teams", "matchups"):
        if not filled.get(field) and entry.get(field):
            filled[field] = [dict(x) for x in entry[field]]
            supplied = True
    if not supplied:
        # The file froze its own identity since the manifest was written
        # (or the entry is empty): nothing came from the manifest, so the
        # snapshot must not say it did.
        return snapshot, None
    filled["identity_source"] = MANIFEST_NAME
    return filled, None
