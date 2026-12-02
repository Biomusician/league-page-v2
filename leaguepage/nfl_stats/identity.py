"""Exact Sleeper -> GSIS identities, with the evidence for every mapping. No name joins.

Three independent methods (recon D):

  roster_file   nflverse weekly rosters carry a `sleeper_id` beside `gsis_id`
  sleeper_dict  Sleeper's own player record sometimes carries `gsis_id`
                (with stray whitespace, stripped here)
  third_party   Sleeper's rotowire_id / sportradar_id equal to the same id on
                an nflverse roster row, which carries the gsis_id

A Sleeper id resolves only when every method that says anything names the
same GSIS id, and no other Sleeper id claims that GSIS id. Disagreement is a
CONFLICT and blocks scoring until a git-tracked override (with a written
reason) settles it. Both sources contain real errors -- roster files map
one TE's gsis to two Sleeper ids; the Sleeper dict swaps two players' gsis --
so neither is trusted alone.

DST identities are NFL team abbreviations; Sleeper's LAR is nflverse's LA.
"""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from leaguepage.nfl_stats.derive import iter_rows

OVERRIDES_PATH = Path(__file__).resolve().parents[2] / "config" / "worstball" / "identity_overrides.json"

RESOLVED = "RESOLVED"
OVERRIDDEN = "OVERRIDDEN"
CONFLICT = "CONFLICT"
UNRESOLVED = "UNRESOLVED"

# Sleeper DEF id -> nflverse team abbreviation, where they differ. Historical
# nflverse abbreviations (OAK before 2020, LV after) match Sleeper's.
SLEEPER_TO_NFLVERSE_TEAM = {"LAR": "LA"}
NFL_TEAMS = frozenset("ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LA LAC LV MIA MIN NE NO NYG "
                      "NYJ PHI PIT SEA SF TB TEN WAS".split()) | {"OAK", "SD", "STL"}


def dst_team(sleeper_def_id: str) -> str | None:
    team = SLEEPER_TO_NFLVERSE_TEAM.get(sleeper_def_id, sleeper_def_id)
    return team if team in NFL_TEAMS else None


@dataclass
class Mapping:
    sleeper_id: str
    gsis_id: str | None
    state: str
    methods: dict = field(default_factory=dict)    # method -> gsis it named
    evidence: list = field(default_factory=list)   # human-readable lines
    conflicts: list = field(default_factory=list)


def roster_file_index(paths: list[Path]) -> tuple[dict, dict, dict]:
    """From nflverse weekly roster files: sleeper->{gsis: [seasons]}, rotowire->gsis, sportradar->gsis."""
    by_sleeper: dict = defaultdict(lambda: defaultdict(set))
    by_rotowire: dict = defaultdict(set)
    by_sportradar: dict = defaultdict(set)
    for path in paths:
        for r in iter_rows(path, ("gsis_id", "sleeper_id", "season")):
            gsis = (r.get("gsis_id") or "").strip()
            if not gsis or gsis == "NA":
                continue
            sid = (r.get("sleeper_id") or "").strip()
            if sid and sid != "NA":
                by_sleeper[sid][gsis].add(r["season"])
            rw = (r.get("rotowire_id") or "").strip()
            if rw and rw != "NA":
                by_rotowire[rw].add(gsis)
            sr = (r.get("sportradar_id") or "").strip()
            if sr and sr != "NA":
                by_sportradar[sr].add(gsis)
    return by_sleeper, by_rotowire, by_sportradar


def load_overrides(path: Path = OVERRIDES_PATH) -> dict:
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    out = {}
    for row in data.get("overrides", []):
        if not row.get("reason"):
            raise ValueError(f"identity override for {row.get('sleeper_id')} has no reason")
        out[str(row["sleeper_id"])] = row
    return out


def resolve(sleeper_ids: list[str], sleeper_meta: dict, roster_index: tuple, overrides: dict | None = None,
            source_note: str = "") -> dict[str, Mapping]:
    by_sleeper, by_rotowire, by_sportradar = roster_index
    overrides = overrides or {}
    out: dict[str, Mapping] = {}
    for sid in sorted(set(sleeper_ids)):
        m = Mapping(sid, None, UNRESOLVED)
        named: dict[str, set] = defaultdict(set)   # gsis -> methods
        rf = by_sleeper.get(sid, {})
        for gsis, seasons in rf.items():
            named[gsis].add("roster_file")
            m.evidence.append(f"roster_file: sleeper {sid} -> {gsis} in {','.join(sorted(seasons))} {source_note}".strip())
        meta = sleeper_meta.get(sid) or {}
        if meta.get("gsis_id"):
            named[meta["gsis_id"]].add("sleeper_dict")
            m.evidence.append(f"sleeper_dict: gsis_id {meta['gsis_id']}")
        for key, index in (("rotowire_id", by_rotowire), ("sportradar_id", by_sportradar)):
            val = meta.get(key)
            if val is None or str(val).strip() in ("", "NA"):
                continue
            for gsis in index.get(str(val).strip(), ()):
                named[gsis].add(f"third_party:{key}")
                m.evidence.append(f"third_party: {key} {val} -> {gsis}")
        m.methods = {g: sorted(ms) for g, ms in named.items()}
        if len(named) == 1:
            m.gsis_id = next(iter(named))
            m.state = RESOLVED
        elif len(named) > 1:
            m.state = CONFLICT
            m.conflicts.append(f"methods disagree: {m.methods}")
        if sid in overrides:
            o = overrides[sid]
            m.gsis_id, m.state = o["gsis_id"], OVERRIDDEN
            m.evidence.append(f"override: {o['gsis_id']} -- {o['reason']}")
        out[sid] = m
    # one GSIS id claimed by two Sleeper ids is a conflict for both
    claims: dict = defaultdict(list)
    for sid, m in out.items():
        if m.gsis_id and m.state in (RESOLVED, OVERRIDDEN):
            claims[m.gsis_id].append(sid)
    for gsis, sids in claims.items():
        if len(sids) > 1:
            for sid in sids:
                out[sid].state = CONFLICT
                out[sid].conflicts.append(f"gsis {gsis} also claimed by sleeper {sorted(set(sids) - {sid})}")
                out[sid].gsis_id = None
    return out


def usable(m: Mapping | None) -> bool:
    return m is not None and m.state in (RESOLVED, OVERRIDDEN) and bool(m.gsis_id)
