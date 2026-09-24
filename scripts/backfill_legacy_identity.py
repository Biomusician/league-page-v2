"""Give the issues published before snapshots froze identity their identity.

    .venv/Scripts/python.exe scripts/backfill_legacy_identity.py           # report
    .venv/Scripts/python.exe scripts/backfill_legacy_identity.py --write   # write the manifest

Writes ONE file, `published/legacy_identity.json`, and touches nothing else:
not the published files, not their prose, not their dates. The manifest is
read by `leaguepage.legacy_identity` and merged in memory, so a reader of
an old issue sees exactly the page they saw before and no correction.

Every roster id is resolved from evidence that existed at or before the
file's freeze, in this order, and the evidence is recorded beside the
answer:

  1. a commissioner override confirmed at or before the freeze that names
     the team the heading names;
  2. the Sleeper team name a packet of the day recorded on a roster, when
     no other roster ever carried that name in any packet;
  3. for a draft capsule, the players it names and the roster that drafted
     them, when they all point at one roster;
  4. for a heading in one revision of an issue, the same rank and figure in
     another revision of it whose name resolves.

A game heading needs one side resolved: the week's Sleeper schedule pairs
that roster with exactly one other, and when both sides resolve they must
agree with it. Today's names are never evidence. A file with a heading
this cannot place is reported and left off the manifest, on the reader it
has now, rather than guessed at.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage import legacy_identity, matchup_identity as mi  # noqa: E402
from leaguepage.config import EDITORIAL_DIR, LEAGUES, PUBLISHED_DIR, week_of  # noqa: E402
from leaguepage.draft_analysis import slugify  # noqa: E402
from leaguepage.pubqa import _HEAD_NUM_RE, _HEAD_SCORE_RE  # noqa: E402
from leaguepage.storage import Storage  # noqa: E402

RANKED_HEADING_RE = re.compile(r"^#{2,4}[ \t]+(\d{1,2})[.)][ \t]+(.+?)[ \t]*$", re.M)
METHOD = "scripts/backfill_legacy_identity.py v1"


# ------------------------------------------------------------- evidence

def _packet_names(league_slug: str, season: str) -> list[tuple[str, int, str]]:
    """(built_at, roster_id, team_name) for every packet on disk. The
    packets are gitignored and local; their modification time is the day
    they were built, and the team name is what Sleeper reported that day."""
    out = []
    root = EDITORIAL_DIR / season / league_slug
    for path in root.glob("**/generated/data.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        when = dt.datetime.fromtimestamp(os.path.getmtime(path), dt.timezone.utc).isoformat(timespec="seconds")
        teams = data.get("teams")
        if not teams and isinstance(data.get("matchup"), dict):
            teams = data["matchup"].get("teams")
        for t in teams or []:
            name = (t.get("team_name") or "").strip()
            if t.get("roster_id") is not None and name and not name.startswith("Roster "):
                out.append((when, int(t["roster_id"]), name))
    return sorted(out)


def _draft_picks(storage: Storage, league) -> dict[str, int]:
    """player full name -> the roster that drafted him."""
    out: dict[str, int] = {}
    for d in storage.get_drafts_for_league(league.league_id):
        for p in storage.get_draft_picks(d["draft_id"]):
            if p.get("roster_id") is None:
                continue
            pl = storage.get_player(p.get("player_id")) or p.get("metadata") or {}
            name = pl.get("full_name") or " ".join(
                x for x in (pl.get("first_name"), pl.get("last_name")) if x).strip()
            if name:
                out[name] = int(p["roster_id"])
    return out


def _schedule(storage: Storage, league, week: int) -> dict[int, int]:
    """roster -> opponent that week."""
    by_mid: dict[int, list[int]] = {}
    for r in storage.get_matchups(league.league_id, week):
        if r.get("matchup_id") is not None:
            by_mid.setdefault(r["matchup_id"], []).append(int(r["roster_id"]))
    out = {}
    for pair in by_mid.values():
        if len(pair) == 2:
            out[pair[0]], out[pair[1]] = pair[1], pair[0]
    return out


def _side_base(side: str) -> str:
    """A heading side without its record: the name as the issue wrote it,
    callsign and all. "Swanson (0-1)" is Swanson; "SHACtin' a Fool (SHAC;
    1-0)" is SHACtin' a Fool (SHAC)."""
    side = side.strip().strip("*_ ")
    side = re.sub(r"\s*\(\s*\d+-\d+(?:-\d+)?\s*\)\s*$", "", side)
    side = re.sub(r"[;,]\s*\d+-\d+(?:-\d+)?\s*\)", ")", side)
    return side.strip()


class Resolver:
    def __init__(self, storage: Storage, league, season: str):
        self.overrides = storage.get_public_team_name_rows(league.slug)
        self.packets = _packet_names(league.slug, season)
        self.picks = _draft_picks(storage, league)

    def by_override(self, name: str, frozen: str) -> tuple[int | None, str | None]:
        admissible = {rid: v["public_name"] for rid, v in self.overrides.items()
                      if v.get("confirmed_at") and v["confirmed_at"] <= frozen}
        rid = mi.resolve_side(name, admissible, extend=False)
        if rid is None:
            return None, None
        return rid, (f"commissioner override '{admissible[rid]}' on roster {rid}, "
                     f"confirmed {self.overrides[rid]['confirmed_at'][:19]}, before the freeze")

    def by_packet(self, name: str) -> tuple[int | None, str | None]:
        wanted = {mi._fold(c) for c in mi._candidates(name)}
        hits: dict[int, list[str]] = {}
        for when, rid, pname in self.packets:
            if mi._fold(pname) in wanted or mi._fold(re.sub(r"\s*\([^)]*\)\s*$", "", pname)) in wanted:
                hits.setdefault(rid, []).append(when[:10])
        if len(hits) != 1:
            return None, None
        rid, days = next(iter(hits.items()))
        return rid, (f"Sleeper team name on roster {rid} in the packet(s) built "
                     f"{', '.join(sorted(set(days)))}; no other roster ever carried it")

    def by_picks(self, body: str) -> tuple[int | None, str | None]:
        hits: dict[int, list[str]] = {}
        for player, rid in self.picks.items():
            if player in body:
                hits.setdefault(rid, []).append(player)
        if len(hits) != 1:
            return None, None
        rid, players = next(iter(hits.items()))
        return rid, f"names {', '.join(sorted(players))}, drafted by roster {rid}"

    def resolve(self, name: str, frozen: str, body: str = "") -> tuple[int | None, str | None]:
        for step in (lambda: self.by_override(name, frozen),
                     lambda: self.by_packet(name),
                     lambda: self.by_picks(body) if body else (None, None)):
            rid, why = step()
            if rid is not None:
                return rid, why
        return None, None


# ------------------------------------------------------------- one file

def _ranked(snapshot: dict) -> list[dict]:
    """[{rank, figure, name, body}] for every ranked heading in the issue."""
    out = []
    for s in snapshot.get("sections") or []:
        md = s.get("content_md") or ""
        heads = list(RANKED_HEADING_RE.finditer(md))
        for i, m in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(md)
            raw = m.group(2)
            fig = _HEAD_SCORE_RE.search(raw)
            name = _HEAD_SCORE_RE.sub("", _HEAD_NUM_RE.sub("", raw)).strip()
            out.append({"rank": int(m.group(1)), "figure": fig.group(1) if fig else None,
                        "name": name, "body": md[m.end():end]})
    return out


def _ctp_headings(snapshot: dict) -> list[str]:
    section = next((s for s in snapshot.get("sections") or []
                    if s.get("module_key") == mi.CTP_MODULE), None)
    if not section:
        return []
    return [h for h, _body in mi.split_ctp(section.get("content_md") or "")]


def backfill_file(storage: Storage, league, path: Path, resolver: Resolver,
                  siblings: list[dict]) -> tuple[dict | None, list[str]]:
    """(manifest entry, problems). No entry when anything is unresolved."""
    snap = json.loads(path.read_text(encoding="utf-8"))
    if snap.get("teams") or snap.get("matchups"):
        return None, ["carries its own identity; nothing to backfill"]
    frozen = mi.frozen_at(snap)
    problems: list[str] = []
    named: dict[int, tuple[str, str]] = {}     # rid -> (name as written, evidence)

    def claim(rid: int, name: str, why: str, where: str) -> None:
        if rid in named and mi._fold(named[rid][0]) != mi._fold(name):
            problems.append(f"{where}: roster {rid} is both '{named[rid][0]}' and '{name}'")
            return
        named.setdefault(rid, (name, why))

    # ranked headings, with the revision chain as the last resort
    for row in _ranked(snap):
        rid, why = resolver.resolve(row["name"], frozen, row["body"])
        if rid is None:
            for other in siblings:
                for orow in _ranked(other):
                    if orow["rank"] == row["rank"] and orow["figure"] == row["figure"] \
                            and orow["name"] != row["name"]:
                        orid, owhy = resolver.resolve(orow["name"], mi.frozen_at(other), orow["body"])
                        if orid is not None:
                            rid = orid
                            why = (f"the same rank and figure in revision "
                                   f"{other.get('revision') or 1} reads '{orow['name']}': {owhy}")
                            break
                if rid is not None:
                    break
        if rid is None:
            problems.append(f"ranked heading '{row['name']}' names no roster this can prove")
            continue
        claim(rid, row["name"], why, f"ranked heading '{row['name']}'")

    # game headings, through the schedule
    matchups: list[dict] = []
    # The legacy files carry no `week`; the key says which week they are.
    week = snap.get("week") or week_of(str(snap.get("revises") or snap.get("issue_key") or ""))
    for heading in _ctp_headings(snap):
        sides = mi._VS_RE.split(heading)
        if len(sides) != 2 or week is None:
            problems.append(f"heading '{heading}' is not two sides of a week")
            continue
        schedule = _schedule(storage, league, int(week))
        rids: list[int | None] = []
        whys: list[str] = []
        for side in sides:
            rid, why = resolver.resolve(_side_base(side), frozen)
            rids.append(rid)
            whys.append(why or "")
        if rids[0] is None and rids[1] is None:
            problems.append(f"heading '{heading}': neither side names a roster this can prove")
            continue
        if None in rids:
            known = rids[0] if rids[0] is not None else rids[1]
            partner = schedule.get(known)
            if partner is None:
                problems.append(f"heading '{heading}': roster {known} had no game in week {week}")
                continue
            idx = rids.index(None)
            rids[idx] = partner
            whys[idx] = f"the week-{week} schedule pairs roster {known} with roster {partner}"
        elif schedule.get(rids[0]) != rids[1]:
            problems.append(f"heading '{heading}': rosters {rids[0]} and {rids[1]} did not play in week {week}")
            continue
        for side, rid, why in zip(sides, rids, whys):
            claim(int(rid), _side_base(side), why, f"heading '{heading}'")
        matchups.append({"heading": heading, "key": mi.matchup_key(int(week), rids),
                         "roster_ids": sorted(int(r) for r in rids),
                         "names": [_side_base(s) for s in sides]})

    if problems:
        return None, problems

    # every roster the issue does not name but an override then named
    for rid, v in resolver.overrides.items():
        if rid not in named and v.get("confirmed_at") and v["confirmed_at"] <= frozen:
            named[rid] = (v["public_name"],
                          f"not named in the issue; the override in force, confirmed {v['confirmed_at'][:19]}")
    used: set[str] = set()
    teams = []
    for rid in sorted(named):
        name, why = named[rid]
        base = slugify(name)
        slug = base if base not in used else f"{base}-{rid}"
        used.add(slug)
        override = resolver.overrides.get(rid) or {}
        from_override = bool(override.get("confirmed_at")) and override["confirmed_at"] <= frozen \
            and mi._fold(override["public_name"]) == mi._fold(name)
        teams.append({"roster_id": rid, "public_name": name,
                      "source": "commissioner" if from_override else "issue-text",
                      "confirmed_at": override.get("confirmed_at") if from_override else None,
                      "slug": slug})
    return {
        "sha256": legacy_identity.sha256_of(path),
        "issue_key": snap.get("issue_key"), "revision": int(snap.get("revision") or 1),
        "frozen_at": frozen, "teams": teams, "matchups": matchups,
        "evidence": {str(rid): named[rid][1] for rid in sorted(named)},
        "backfilled_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "method": METHOD,
    }, []


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--published-dir", type=Path, default=PUBLISHED_DIR)
    args = ap.parse_args()
    pdir = args.published_dir
    existing = legacy_identity.load(pdir)
    entries: dict[str, dict] = dict(existing)
    skipped: dict[str, list[str]] = {}
    with Storage() as s:
        for league in LEAGUES:
            root = pdir / league.slug
            if not root.exists():
                continue
            for season_dir in sorted(p for p in root.iterdir() if p.is_dir()):
                season = season_dir.name
                resolver = Resolver(s, league, season)
                files = sorted(season_dir.glob("*.json"))
                loaded = {p: json.loads(p.read_text(encoding="utf-8")) for p in files}
                for path in files:
                    key = legacy_identity.entry_key(path, pdir)
                    if key in existing and existing[key].get("sha256") == legacy_identity.sha256_of(path):
                        print(f"= {key}: already in the manifest")
                        continue
                    snap = loaded[path]
                    fam = [v for p, v in loaded.items()
                           if p != path and (v.get("revises") or v.get("issue_key")) ==
                           (snap.get("revises") or snap.get("issue_key"))]
                    entry, problems = backfill_file(s, league, path, resolver, fam)
                    if entry is None:
                        skipped[key] = problems
                        print(f"- {key}: {'; '.join(problems)}")
                        continue
                    entries[key] = entry
                    print(f"+ {key}: {len(entry['teams'])} rosters, {len(entry['matchups'])} games")
                    for rid, why in entry["evidence"].items():
                        nm = next(t["public_name"] for t in entry["teams"] if str(t["roster_id"]) == rid)
                        print(f"     {rid:>2} {nm[:34]:34} {why}")
    print(f"\n{len(entries)} entr{'y' if len(entries) == 1 else 'ies'}; {len(skipped)} left on the compatibility reader")
    if not args.write:
        print("dry run; re-run with --write to write the manifest")
        return 0
    out = {"version": legacy_identity.VERSION,
           "written_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "entries": dict(sorted(entries.items()))}
    legacy_identity.manifest_path(pdir).write_text(
        json.dumps(out, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {legacy_identity.manifest_path(pdir)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
