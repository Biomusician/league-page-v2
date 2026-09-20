"""Where the three sources agree, and where they do not.

A number from one source is a fact. The story is usually in the seam
between two of them: Fantasy Bot says the roster is thin at running back,
the DFS market likes this week's starter anyway, and the box score says
the bench outscored him last Sunday. Each of those alone is a stat. Put
together they are a lineup story with evidence behind it.

This module makes those comparisons and nothing else. It computes no
values, projections or rankings of its own: it reads the league's own
results, Fantasy Bot's season-long analytics and the DFS week snapshot,
and reports the handful of named patterns where two of them point in
different directions.

Every observation carries its sources. A comparison whose inputs are not
both CURRENT is not made at all, and the brief says which source was
missing, because "the sources disagree" is only interesting when both
sources are actually talking about this week.

The output is private drafting evidence. The prose that comes out of it
should carry the implication, not the numbers: "everything except last
week's box score still likes him" reads like a newspaper, and "value 63.2,
DK median 17.41" reads like a dashboard.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from leaguepage import dfs_lab, fantasy_bot
from leaguepage import research_sources as rs
from leaguepage.config import League
from leaguepage.storage import Storage

# The week-level file every brief points at.
FILE_NAME = "CROSS_SOURCE.md"

# A projection has to beat the man in front of him by more than noise
# before it is a story. DraftKings points, on the DFS side.
PROJECTION_EDGE = 2.0
# Last week's actual gap that turns "depth" into "a decision".
SCORED_EDGE = 3.0


@dataclass
class Observation:
    """One cross-source finding, with the evidence it came from."""

    kind: str
    subject: str
    headline: str
    lines: list[str] = field(default_factory=list)
    refs: list[str] = field(default_factory=list)
    roster_id: int | None = None

    def as_md(self) -> str:
        out = [f"- {self.headline}"]
        out += [f"  - {line}" for line in self.lines]
        if self.refs:
            out.append(f"  - evidence: {', '.join(self.refs)}")
        return "\n".join(out)


def _lineup(storage: Storage, league: League, week: int) -> dict[int, dict]:
    """roster_id -> {starters, points} for a played week."""
    out = {}
    for row in storage.get_matchups(league.league_id, week) or []:
        out[row["roster_id"]] = {"starters": list(row.get("starters") or []),
                                 "points": dict(row.get("players_points") or {})}
    return out


def _position(storage: Storage, player_id: str) -> str:
    return ((storage.get_player(player_id) or {}).get("position") or "").upper()


def _name(storage: Storage, player_id: str) -> str:
    return (storage.get_player(player_id) or {}).get("full_name") or str(player_id)


def observations(storage: Storage, league: League, season: str, week: int, *,
                 fb: rs.SourceState, dfs: rs.SourceState,
                 roster_ids: list[int] | None = None) -> list[Observation]:
    """The named cross-source patterns for this league-week.

    `week` is the week being written about, so last week's box score is
    `week - 1`. An empty list is a normal answer: most weeks most rosters
    have nothing the sources disagree about.
    """
    out: list[Observation] = []
    if not (fb.usable or dfs.usable):
        return out
    rosters = {r["roster_id"]: list(r.get("players") or [])
               for r in storage.get_rosters(league.league_id)}
    wanted = roster_ids if roster_ids is not None else sorted(rosters)
    last = _lineup(storage, league, week - 1) if week > 1 else {}
    dfs_rows = dfs_lab.by_sleeper_id(dfs) if dfs.usable else {}

    for rid in wanted:
        players = rosters.get(rid) or []
        starters = set((last.get(rid) or {}).get("starters") or [])
        points = (last.get(rid) or {}).get("points") or {}
        team = fantasy_bot.team(fb, rid) if fb.usable else {}

        # 1. A season-long hole the current week happens to cover.
        for need in (team.get("needs") or []):
            pos = (need.get("position") if isinstance(need, dict) else str(need)).upper()
            if not pos:
                continue
            best = None
            for pid in players:
                if pid not in starters or _position(storage, pid) != pos:
                    continue
                row = dfs_rows.get(str(pid))
                proj = dfs_lab.projection(row) if row else None
                if proj is not None and (best is None or proj > best[1]):
                    best = (pid, proj)
            if not best:
                continue
            out.append(Observation(
                "weakness_covered_this_week", _name(storage, best[0]),
                f"{league.display_name}: the {pos} hole is real and this week may hide it.",
                [f"Fantasy Bot has this roster needing {pos} across the season.",
                 f"The DFS week has {_name(storage, best[0])} at {best[1]} "
                 f"({dfs_lab.SCORING_NOTE}).",
                 "Implication: the weakness stays; this week's matchup is not the proof."],
                [fantasy_bot.ref(league.slug, season, week, f"need:{rid}:{pos}"),
                 dfs_lab.ref(season, week, f"proj:{best[0]}")], roster_id=rid))

        # 2. A bench player the other two sources both prefer.
        for pid in players:
            if pid in starters:
                continue
            pos = _position(storage, pid)
            rivals = [s for s in starters if _position(storage, s) == pos]
            if not rivals:
                continue
            bench_row, bench_val = dfs_rows.get(str(pid)), fantasy_bot.player(fb, pid)
            bench_proj = dfs_lab.projection(bench_row) if bench_row else None
            for starter in rivals:
                start_row = dfs_rows.get(str(starter))
                start_proj = dfs_lab.projection(start_row) if start_row else None
                start_val = fantasy_bot.player(fb, starter)
                scored = float(points.get(pid, 0) or 0) - float(points.get(starter, 0) or 0)
                projected_better = (bench_proj is not None and start_proj is not None
                                    and bench_proj - start_proj >= PROJECTION_EDGE)
                valued_better = (bench_val.get("value") is not None
                                 and start_val.get("value") is not None
                                 and bench_val["value"] > start_val["value"])
                if not (projected_better and (valued_better or scored >= SCORED_EDGE)):
                    continue
                lines = [f"The DFS week projects {_name(storage, pid)} at {bench_proj} "
                         f"against {_name(storage, starter)} at {start_proj} "
                         f"({dfs_lab.SCORING_NOTE})."]
                if valued_better:
                    lines.append(f"Fantasy Bot values {_name(storage, pid)} above "
                                 f"{_name(storage, starter)} in this format.")
                if scored >= SCORED_EDGE:
                    lines.append(f"Week {week - 1} in this league: "
                                 f"{points.get(pid, 0)} on the bench against "
                                 f"{points.get(starter, 0)} in the lineup.")
                lines.append("Implication: a lineup decision with a record, "
                             "not generic depth commentary.")
                out.append(Observation(
                    "lineup_pressure", _name(storage, pid),
                    f"{_name(storage, pid)} is the lineup question at {pos}.",
                    lines,
                    [dfs_lab.ref(season, week, f"proj:{pid}"),
                     dfs_lab.ref(season, week, f"proj:{starter}"),
                     fantasy_bot.ref(league.slug, season, week, f"value:{pid}"),
                     f"sleeper:matchup:{league.league_id}:{week - 1}:{rid}"],
                    roster_id=rid))
                break

        # 3. A good player in a bad week, which is not the same thing.
        for pid in players:
            val = fantasy_bot.player(fb, pid) if fb.usable else {}
            row = dfs_rows.get(str(pid))
            proj = dfs_lab.projection(row) if row else None
            pct = val.get("percentile")
            if pct is None or proj is None or pct < 0.75:
                continue
            slate_at_pos = [dfs_lab.projection(r) for r in dfs_rows.values()
                            if (r.get("position") or "").upper() == _position(storage, pid)]
            slate_at_pos = sorted(p for p in slate_at_pos if p is not None)
            if len(slate_at_pos) < 8:
                continue
            median = slate_at_pos[len(slate_at_pos) // 2]
            if proj >= median:
                continue
            out.append(Observation(
                "good_player_bad_week", _name(storage, pid),
                f"{_name(storage, pid)} is a good player with a bad week in front of him.",
                [f"Fantasy Bot has him in the top quarter of this league's "
                 f"{_position(storage, pid)}s.",
                 f"The DFS week has him at {proj} against a slate median of "
                 f"{median} ({dfs_lab.SCORING_NOTE}).",
                 "Implication: do not confuse a good player with a good start "
                 "this week; say which one is meant."],
                [fantasy_bot.ref(league.slug, season, week, f"value:{pid}"),
                 dfs_lab.ref(season, week, f"proj:{pid}")], roster_id=rid))
    return out


def evidence_block(storage: Storage, league: League, season: str, week: int, *,
                   fb: rs.SourceState, dfs: rs.SourceState,
                   roster_ids: list[int], found: list[Observation],
                   caveats: list[str] | None = None) -> str:
    """The full private evidence file for one matchup or one week.

    Source freshness, then each roster's season-long picture, then its
    starters' current week, then the seams between them. Each source is
    named where its numbers sit, so a brief can never present one tool's
    number as the other's, or either as this league's own scoring.
    """
    from leaguepage.ownership import labels as owner_labels

    who = owner_labels(storage, league)
    rosters = {r["roster_id"]: list(r.get("players") or [])
               for r in storage.get_rosters(league.league_id)}
    last = _lineup(storage, league, week - 1) if week > 1 else {}
    out = [brief_block(fb, dfs, found, caveats=caveats).rstrip("\n"), ""]
    for rid in roster_ids:
        out += [f"### {who.get(rid) or f'Roster {rid}'}: the outside view", ""]
        out += [f"- {line}" for line in fantasy_bot.evidence_lines(fb, rid)]
        starters = list((last.get(rid) or {}).get("starters") or []) or rosters.get(rid, [])
        lines = dfs_lab.evidence_lines(dfs, [str(p) for p in starters][:12])
        out += [f"- {line}" for line in lines]
        out.append("")
    return "\n".join(out) + "\n"


def brief_block(fb: rs.SourceState, dfs: rs.SourceState,
                found: list[Observation], *, caveats: list[str] | None = None) -> str:
    """The private cross-source section of a drafting brief.

    It always states both sources' freshness, including when they are
    missing, so an absent source reads as absent rather than as silence.
    """
    out = ["## Cross-source evidence (private)", "",
           "Facts first, then the seam between sources. Publish the implication,",
           "never the dashboard: a number appears only when it carries the point.",
           "", "### Source freshness", "",
           f"- {fb.brief_line()}", f"- {dfs.brief_line()}"]
    for warning in (fb.warnings + dfs.warnings)[:6]:
        out.append(f"- warning: {warning}")
    for caveat in (caveats or [])[:6]:
        out.append(f"- caveat: {caveat}")
    out += ["", "### What the sources say together", ""]
    if not found:
        out.append("- Nothing this week: no pattern where two current sources "
                   "point different ways. Do not manufacture one.")
    else:
        out += [obs.as_md() for obs in found]
    out += ["", "### The hierarchy, when they conflict", "",
            "1. What actually happened in this league, and the real lineup.",
            "2. Fantasy Bot's season-long read of this league.",
            "3. This week's DFS market view, in DraftKings scoring.",
            "Real results and current ownership always win. Analytics explain "
            "what a decision meant; they never overrule what it was.", ""]
    return "\n".join(out) + "\n"
