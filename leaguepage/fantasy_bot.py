"""Fantasy Bot's league analytics, as an imported snapshot.

Fantasy Bot already answers the season-long questions this paper keeps
asking: what a player is worth in THIS league's format, which roster is
short of what, where the replacement level sits, whether the ranking
sources agree about a player. None of that is recomputed here.

The snapshot is produced in Fantasy Bot by its own export command, copied
in by `scripts/import_fantasy_bot.py`, and read here. This module never
runs that tool, never reads its database and never imports its code: the
coupling is one JSON file with a documented shape.

What it answers is deliberately narrow, because the hierarchy puts real
league results above analytics. Fantasy Bot explains what a manager's
decisions MEANT. It never overrides what happened, who owns whom now, or
this week's news.
"""
from __future__ import annotations

from pathlib import Path

from leaguepage import research_sources as rs
from leaguepage.config import League
from leaguepage.storage import Storage

SOURCE_KEY = "fantasy_bot"
SOURCE_NAME = "Fantasy Bot"
KIND = "league_analytics"


def snapshot_path(league_slug: str, season: str, week: int,
                  base_dir: Path | None = None) -> Path:
    root = Path(base_dir) if base_dir else rs.REFDATA_DIR
    return root / "analytics" / f"{league_slug}-{season}-week-{week:02d}.json"


def load(league: League, season: str, week: int, *,
         base_dir: Path | None = None, storage: Storage | None = None) -> rs.SourceState:
    """This league-week's analytics, with a verdict on whether to cite it."""
    snap = rs.load(snapshot_path(league.slug, season, week, base_dir))
    if snap is not None and snap.league_slug and snap.league_slug != league.slug:
        return rs.SourceState(SOURCE_KEY, SOURCE_NAME, rs.STALE,
                              f"the file on disk is {snap.league_slug}'s, not "
                              f"{league.slug}'s.", snapshot=snap)
    return rs.state_of(snap, source_key=SOURCE_KEY, source_name=SOURCE_NAME,
                       season=season, week=week, storage=storage, league=league,
                       missing_reason=("Run Fantasy Bot's export, then "
                                       "scripts/import_fantasy_bot.py."))


def _payload(state: rs.SourceState) -> dict:
    return state.snapshot.payload if state.snapshot else {}


def team(state: rs.SourceState, roster_id: int) -> dict:
    """One roster's season-long picture, or {} when there is none."""
    return (_payload(state).get("teams") or {}).get(str(roster_id)) or {}


def player(state: rs.SourceState, player_id: str) -> dict:
    """One player's value, tier, role and source agreement, by Sleeper id."""
    return (_payload(state).get("players") or {}).get(str(player_id)) or {}


def ids(state: rs.SourceState) -> dict:
    """Sleeper id -> the other systems' ids, which is how a DFS row finds
    its way to a roster. Fantasy Bot already keeps this ladder."""
    return _payload(state).get("ids") or {}


def caveats(state: rs.SourceState) -> list[str]:
    """The tool's own documented distortions for this league, so a brief
    never quotes a number the source itself says to distrust."""
    return list(_payload(state).get("caveats") or [])


def upstream_sources(state: rs.SourceState) -> list[dict]:
    """What Fantasy Bot itself was reading, and how old that was."""
    return list(_payload(state).get("sources") or [])


def ref(league_slug: str, season: str, week: int, what: str) -> str:
    """An evidence id, in the scheme `evidence.py` already owns."""
    from leaguepage.evidence import fantasy_bot_ref

    return fantasy_bot_ref(league_slug, season, week, what)


def evidence_lines(state: rs.SourceState, roster_id: int) -> list[str]:
    """A roster's analytics as plain brief lines, or the reason there are
    none. Numbers carry their source; nothing is invented to fill a gap."""
    if not state.usable:
        return [state.brief_line()]
    t = team(state, roster_id)
    if not t:
        return [f"{SOURCE_NAME}: no analytics for this roster in the snapshot."]
    out = []
    if t.get("status_label"):
        out.append(f"team status: {t['status_label']}")
    if t.get("projected_points") is not None:
        out.append(f"projected starters: {t['projected_points']}")
    if t.get("strength_percentile") is not None:
        out.append(f"roster strength: {float(t['strength_percentile']):.0%} percentile "
                   f"of this league")
    for need in (t.get("needs") or [])[:3]:
        if isinstance(need, dict):
            out.append(f"need: {need.get('position')} ({need.get('severity', 'noted')})")
        else:
            out.append(f"need: {need}")
    for pos, rep in sorted((t.get("replacement") or {}).items())[:3]:
        best, worst = rep.get("best_free_agent_proj"), rep.get("worst_starter_proj")
        if best is None or worst is None:
            continue
        out.append(f"replacement at {pos}: best free agent {best}/wk against "
                   f"worst starter {worst}/wk ({rep.get('scarcity_label', 'unlabelled')})")
    return out
