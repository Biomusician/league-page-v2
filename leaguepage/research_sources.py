"""Imported research snapshots, and whether they are fresh enough to use.

Two outside tools already answer questions this paper would otherwise have
to guess at, and neither of them is reimplemented here:

  Fantasy Bot          season-long, league-specific analytics: what a
                       player is worth in THIS league, what a roster is
                       short of, what the replacement level is
  DFS Tournament Lab   the current week looking forward: salary, what the
                       market projects, how much the sources disagree

Both land the same way the reference ranks and the NFL schedule already
do: a dated snapshot under `refdata/`, imported by a script, read by a
flat loader, never fetched at page-view or build time. The public site
keeps knowing nothing about either tool.

What this module owns is the part both share: a snapshot's header, and the
answer to "may I cite this today". That answer is one of three words, and
the drafting brief prints it:

  CURRENT      dated for this week, inside its freshness window
  STALE        real data, but too old, or overtaken by roster moves, or
               dated for another week: say so or leave it out
  UNAVAILABLE  no snapshot at all; the brief says so and drafting goes on

Graceful degradation is the point. A missing analytics file is a weekly
issue with less evidence, never a failed build.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path

from leaguepage.config import League
from leaguepage.storage import Storage

CURRENT = "CURRENT"
STALE = "STALE"
UNAVAILABLE = "UNAVAILABLE"

REFDATA_DIR = Path(__file__).resolve().parent.parent / "refdata"

# How old a snapshot may be before the brief stops treating it as this
# week's evidence. Season-long analytics age slowly; a DFS slate is a
# statement about one Sunday and is worthless a week later.
MAX_AGE_HOURS = {"fantasy_bot": 96, "dfs_lab": 96}


@dataclass
class Snapshot:
    """One imported research artifact and its provenance."""

    source_key: str
    source_name: str
    path: Path
    payload: dict
    retrieved_at: str | None = None
    imported_at: str | None = None
    origin: str | None = None
    tool_version: str | None = None
    season: str | None = None
    week: int | None = None
    league_slug: str | None = None
    slate_id: str | None = None
    note: str | None = None

    @property
    def label(self) -> str:
        """`Fantasy Bot (retrieved 2026-09-20)`, the way every other
        reference source labels itself."""
        when = (self.retrieved_at or "")[:10]
        return f"{self.source_name} (retrieved {when})" if when else self.source_name


@dataclass
class SourceState:
    """Whether one source may be cited for this week, and why not."""

    source_key: str
    source_name: str
    state: str
    reason: str = ""
    retrieved_at: str | None = None
    age_hours: float | None = None
    snapshot: Snapshot | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return self.state == CURRENT

    def brief_line(self) -> str:
        """One line for a drafting brief. Never a number without its date."""
        if self.state == UNAVAILABLE:
            return f"{self.source_name}: UNAVAILABLE. {self.reason}".strip()
        age = f", {self.age_hours:.0f}h old" if self.age_hours is not None else ""
        head = f"{self.source_name}: {self.state} (retrieved {(self.retrieved_at or '?')[:16]}{age})"
        return f"{head}. {self.reason}".strip() if self.reason else head


def _parse_ts(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        stamp = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=dt.timezone.utc)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def load(path: Path) -> Snapshot | None:
    """A snapshot from disk, or None. A malformed file is None too: an
    unreadable source is an absent source, never a guessed one."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, NotADirectoryError, OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    head = raw.get("source") or {}
    week = raw.get("week", head.get("week"))
    return Snapshot(
        source_key=head.get("source_key") or raw.get("kind") or "",
        source_name=head.get("source_name") or "",
        path=Path(path), payload=raw,
        retrieved_at=head.get("retrieved_at"), imported_at=head.get("imported_at"),
        origin=head.get("origin"), tool_version=head.get("tool_version"),
        season=str(raw.get("season") or head.get("season") or "") or None,
        week=int(week) if str(week or "").isdigit() else None,
        league_slug=raw.get("league_slug") or head.get("league_slug"),
        slate_id=(raw.get("slate") or {}).get("slate_id") if isinstance(raw.get("slate"), dict) else None,
        note=head.get("note"))


def roster_moves_since(storage: Storage, league: League, week: int,
                       when: str | None) -> int:
    """Completed roster moves in this league after `when`.

    Season-long analytics are computed against a roster. A waiver claim
    after the export means the file describes a team that no longer
    exists, which is the staleness a timestamp alone will not show.
    """
    cutoff = _parse_ts(when)
    if not cutoff:
        return 0
    moves = 0
    for wk in {week, max(1, week - 1)}:
        for tx in storage.get_transactions(league.league_id, wk) or []:
            if (tx.get("status") or "") != "complete":
                continue
            stamp = tx.get("status_updated") or tx.get("created")
            try:
                made = dt.datetime.fromtimestamp(int(stamp) / 1000, dt.timezone.utc)
            except (TypeError, ValueError):
                continue
            if made > cutoff:
                moves += 1
    return moves


def state_of(snapshot: Snapshot | None, *, source_key: str, source_name: str,
             season: str, week: int, max_age_hours: float | None = None,
             missing_reason: str = "", storage: Storage | None = None,
             league: League | None = None) -> SourceState:
    """One source's verdict for this league-week.

    Wrong week is STALE rather than CURRENT even when the file is minutes
    old: a slate is a statement about one set of games.
    """
    if snapshot is None:
        return SourceState(source_key, source_name, UNAVAILABLE,
                           missing_reason or "No snapshot has been imported.")
    limit = max_age_hours if max_age_hours is not None else MAX_AGE_HOURS.get(source_key, 96)
    retrieved = _parse_ts(snapshot.retrieved_at)
    age = (_now() - retrieved).total_seconds() / 3600 if retrieved else None
    warnings = list(snapshot.payload.get("warnings") or [])
    reasons = []
    if snapshot.season and season and str(snapshot.season) != str(season):
        reasons.append(f"dated for season {snapshot.season}, not {season}.")
    if snapshot.week is not None and snapshot.week != week:
        reasons.append(f"dated for week {snapshot.week}, not week {week}.")
    if retrieved is None:
        reasons.append("carries no retrieval time, so its age cannot be shown.")
    elif age is not None and age > limit:
        reasons.append(f"older than this source's {limit:.0f}h window.")
    if storage is not None and league is not None and not reasons:
        moves = roster_moves_since(storage, league, week, snapshot.retrieved_at)
        if moves:
            reasons.append(f"{moves} roster move{'s' if moves != 1 else ''} "
                           f"completed after it was taken.")
    state = STALE if reasons else CURRENT
    return SourceState(source_key, source_name, state, " ".join(reasons),
                       retrieved_at=snapshot.retrieved_at, age_hours=age,
                       snapshot=snapshot, warnings=warnings)


def header(source_key: str, source_name: str, *, retrieved_at: str,
           origin: str, tool_version: str | None = None,
           note: str | None = None) -> dict:
    """The provenance block every imported snapshot carries.

    Matches the reference-rank snapshots: what it is, where it came from,
    when it was taken and when this repo took it.
    """
    return {"source_key": source_key, "source_name": source_name,
            "retrieved_at": retrieved_at, "imported_at": _now().isoformat(),
            "origin": origin, "tool_version": tool_version, "note": note}
