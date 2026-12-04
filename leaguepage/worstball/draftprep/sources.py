"""Fetch and snapshot the outside data the draft board is built from.

The only draft-prep module that touches the network. Every fetch is written
once, immutably, to

    data/worstball/draftprep/snapshots/<kind>/<season>[_w<week>]/<UTC stamp>.json

as {"meta": {...}, "payload": [...]}, with a sha256 of the canonical payload,
so a board can name exactly which projection it read and a rebuild weeks
later reads the same bytes instead of whatever Sleeper serves that day.
Sleeper revises projections in place (a past season's rows were updated
through the season), so "what did we know on date X" is only answerable from
our own dated copies: load_snapshot(..., as_of=X).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from leaguepage.nfl_stats.sources import WB_DATA_DIR

SNAPSHOT_ROOT = WB_DATA_DIR / "draftprep" / "snapshots"
KIND_SLEEPER_PROJ = "sleeper_proj"
PROJ_POSITIONS = ("QB", "RB", "WR", "TE", "K", "DEF")
_STAMP = "%Y%m%dT%H%M%SZ"


def canonical_sha256(payload) -> str:
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _utc(when: datetime | str | None) -> datetime:
    if when is None:
        return datetime.now(timezone.utc)
    if isinstance(when, str):
        when = datetime.fromisoformat(when.replace("Z", "+00:00"))
    if when.tzinfo is None:
        # a naive time is ambiguous across machines; refuse to guess
        raise ValueError(f"{when!r} has no timezone; pass an aware datetime")
    return when.astimezone(timezone.utc)


def snapshot_dir(kind: str, season: int, week: int | None = None, root: Path = SNAPSHOT_ROOT) -> Path:
    return Path(root) / kind / (f"{int(season)}" + (f"_w{int(week)}" if week is not None else ""))


def save_snapshot(kind: str, season: int, payload: list, *, week: int | None = None, url: str = "",
                  retrieved_at: datetime | str | None = None, root: Path = SNAPSHOT_ROOT) -> Path:
    """Write one snapshot; never overwrites (a second save in the same second raises)."""
    when = _utc(retrieved_at).replace(microsecond=0)
    folder = snapshot_dir(kind, season, week, root)
    path = folder / f"{when.strftime(_STAMP)}.json"
    meta = {"kind": kind, "season": int(season), "week": None if week is None else int(week), "url": url,
            "retrieved_at": when.isoformat(), "sha256": canonical_sha256(payload),
            "n_rows": len(payload) if isinstance(payload, (list, dict)) else None}
    folder.mkdir(parents=True, exist_ok=True)
    # "x" mode makes the no-overwrite promise atomic, not a check-then-write race
    with open(path, "x", encoding="utf-8") as fh:
        json.dump({"meta": meta, "payload": payload}, fh, ensure_ascii=False)
    return path


def list_snapshots(kind: str, season: int, week: int | None = None,
                   root: Path = SNAPSHOT_ROOT) -> list[tuple[datetime, Path]]:
    """(retrieved_at, path) oldest first, read from the file names."""
    folder = snapshot_dir(kind, season, week, root)
    if not folder.is_dir():
        return []
    out = []
    for p in folder.glob("*.json"):
        try:
            when = datetime.strptime(p.stem, _STAMP).replace(tzinfo=timezone.utc)
        except ValueError:
            continue   # not ours; ignore rather than guess its time
        out.append((when, p))
    return sorted(out)


def load_snapshot(kind: str, season: int, week: int | None = None, as_of: datetime | str | None = None,
                  root: Path = SNAPSHOT_ROOT) -> dict:
    """The latest snapshot retrieved at or before as_of (None = latest). Verifies its sha256."""
    cutoff = None if as_of is None else _utc(as_of)
    hits = [(w, p) for w, p in list_snapshots(kind, season, week, root) if cutoff is None or w <= cutoff]
    if not hits:
        where = snapshot_dir(kind, season, week, root)
        raise LookupError(f"no {kind} snapshot for {season}"
                          + (f" week {week}" if week is not None else "")
                          + (f" at or before {cutoff.isoformat()}" if cutoff else "") + f" under {where}")
    path = hits[-1][1]
    with open(path, encoding="utf-8") as fh:
        snap = json.load(fh)
    if canonical_sha256(snap["payload"]) != snap["meta"]["sha256"]:
        raise ValueError(f"{path}: payload does not match its recorded sha256")
    snap["meta"]["path"] = str(path)
    return snap


def projections_url(base_url: str, season: int, week: int | None = None,
                    positions: tuple[str, ...] = PROJ_POSITIONS) -> str:
    """The URL SleeperClient.get_projections requests, recorded in the snapshot meta."""
    base = base_url.rstrip("/")
    base = base[:-3] if base.endswith("/v1") else base
    path = f"/projections/nfl/{season}" + (f"/{int(week)}" if week is not None else "")
    return f"{base}{path}?season_type=regular" + "".join(f"&position[]={p}" for p in positions)


def fetch_projections(client, season: int, week: int | None = None, *, positions: tuple[str, ...] = PROJ_POSITIONS,
                      root: Path = SNAPSHOT_ROOT, retrieved_at: datetime | str | None = None) -> dict:
    """Fetch Sleeper projections once and snapshot them (kind sleeper_proj). Returns the snapshot."""
    rows = client.get_projections(season, week, positions)
    if rows is None:
        raise LookupError(f"Sleeper has no projections for {season}" + (f" week {week}" if week else ""))
    if not isinstance(rows, list):
        raise ValueError(f"unexpected projections payload type {type(rows).__name__}")
    url = projections_url(getattr(client, "base_url", ""), season, week, positions)
    path = save_snapshot(KIND_SLEEPER_PROJ, season, rows, week=week, url=url, retrieved_at=retrieved_at, root=root)
    with open(path, encoding="utf-8") as fh:
        snap = json.load(fh)
    snap["meta"]["path"] = str(path)
    return snap
