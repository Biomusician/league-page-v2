"""The DFS Tournament Lab's current-week view, as an imported snapshot.

Where Fantasy Bot looks back across a season, this looks forward at one
Sunday: what the market charges for a player, what the projection sources
expect, and how much they disagree. It answers questions the league's own
data cannot, such as whether last week's breakout is expected to hold, or
whether a benched player is projected better than the man in front of him.

Four things about this source are permanent and have to stay attached to
every number it produces:

  It is DraftKings scoring, not this league's. A DK point is not a Disco
  point, and the brief says so every time.
  It prices one slate. The Thursday and Monday games are not in it, so a
  player can be absent without being unavailable.
  It has no ownership, leverage, contest or Vegas data. Those were left
  out of that project on purpose, so nothing here invents them.
  It knows nothing about fantasy rosters. The join to a manager happens
  here, through the Sleeper id the importer resolved.

A slate belongs to one week. A snapshot dated for another week is stale by
definition, however recently it was taken.
"""
from __future__ import annotations

from pathlib import Path

from leaguepage import research_sources as rs

SOURCE_KEY = "dfs_lab"
SOURCE_NAME = "DFS Tournament Lab"
KIND = "dfs_week"
SCORING_NOTE = "DraftKings scoring, not this league's"


def snapshot_path(season: str, week: int, base_dir: Path | None = None) -> Path:
    root = Path(base_dir) if base_dir else rs.REFDATA_DIR
    return root / "dfs" / f"{season}-week-{week:02d}.json"


def load(season: str, week: int, *, base_dir: Path | None = None) -> rs.SourceState:
    """This week's slate, with a verdict on whether to cite it."""
    snap = rs.load(snapshot_path(season, week, base_dir))
    return rs.state_of(snap, source_key=SOURCE_KEY, source_name=SOURCE_NAME,
                       season=season, week=week,
                       missing_reason=("Run the DFS tool's week export, then "
                                       "scripts/import_dfs.py."))


def _payload(state: rs.SourceState) -> dict:
    return state.snapshot.payload if state.snapshot else {}


def slate(state: rs.SourceState) -> dict:
    return _payload(state).get("slate") or {}


def coverage(state: rs.SourceState) -> dict:
    """How much of the week this slate actually speaks to."""
    return _payload(state).get("coverage") or {}


def rows(state: rs.SourceState) -> list[dict]:
    return list(_payload(state).get("players") or [])


def by_sleeper_id(state: rs.SourceState) -> dict[str, dict]:
    """Sleeper id -> row, for the players the importer could resolve.

    A row the importer could not resolve keeps no Sleeper id and stays out
    of this map: an unmatched name is reported, never attached to whoever
    looked closest.
    """
    out = {}
    for row in rows(state):
        pid = row.get("sleeper_id")
        if pid:
            out[str(pid)] = row
    return out


def unresolved(state: rs.SourceState) -> list[dict]:
    """Priced players the importer could not tie to a Sleeper id."""
    return list(_payload(state).get("unresolved") or [])


def projection(row: dict) -> float | None:
    """The consensus of whatever sources priced him, or None.

    None and zero are different answers: an unpriced player is not a
    player projected to score nothing.
    """
    values = [v for v in (row.get("projections") or {}).values()
              if isinstance(v, (int, float))]
    if not values:
        return None
    return round(sum(values) / len(values), 2)


def disagreement(row: dict) -> dict:
    """How far apart the sources are on him, with their own labels."""
    return {"spread": row.get("disagreement_spread"),
            "relative": row.get("disagreement_relative"),
            "sources": row.get("n_sources_priced")}


def ref(season: str, week: int, what: str) -> str:
    """An evidence id, in the scheme `evidence.py` already owns."""
    from leaguepage.evidence import dfs_ref

    return dfs_ref(season, week, what)


def player_line(row: dict) -> str:
    """One player's current-week line for a private brief."""
    proj = projection(row)
    bits = [f"{row.get('name')} ({row.get('position')}, {row.get('team')})"]
    if row.get("salary"):
        bits.append(f"DK salary {row['salary']}")
    if proj is not None:
        dis = disagreement(row)
        spread = f", sources disagree by {dis['spread']}" if dis.get("spread") else ""
        bits.append(f"projected {proj} ({SCORING_NOTE}, {dis.get('sources') or 0} "
                    f"source{'s' if (dis.get('sources') or 0) != 1 else ''}{spread})")
    else:
        bits.append("no source priced him")
    status = (row.get("availability") or {}).get("status")
    if status and status.lower() not in ("active", "available", ""):
        bits.append(f"availability {status}")
    return "; ".join(bits)


def evidence_lines(state: rs.SourceState, player_ids: list[str]) -> list[str]:
    """The current-week lines for these players, or why there are none."""
    if not state.usable:
        return [state.brief_line()]
    index = by_sleeper_id(state)
    out = []
    missing = []
    for pid in player_ids:
        row = index.get(str(pid))
        if row:
            out.append(player_line(row))
        else:
            missing.append(str(pid))
    cov = coverage(state)
    if missing:
        out.append(f"{len(missing)} of these players are not on this slate. "
                   f"{cov.get('excluded_note') or 'The slate does not cover every game.'}")
    return out
