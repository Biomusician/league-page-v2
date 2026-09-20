"""Import a DFS Tournament Lab week export into refdata/dfs/.

The DFS tool prices one DraftKings slate and says what the market expects
of it. That is the only forward-looking evidence this paper has, and it
comes with four permanent conditions, all of which travel with the file:
DraftKings scoring, one Sunday slate, no ownership or Vegas data, and no
idea what a fantasy league is.

    # in DFS Tournament Lab
    ./.venv/Scripts/dfs-lab.exe export-week --season 2026 --week 3 --out exports/2026-w03.json

    # here
    .venv/Scripts/python.exe scripts/import_dfs.py --week 3 --from "...exports/2026-w03.json"

The join to a manager happens here and only by id. The DFS side keys
players by DraftKings id and carries a MyFantasyLeague id; Sleeper does
not publish one, so the bridge is the crosswalk in the imported Fantasy
Bot snapshots. A row whose id cannot be resolved that way is recorded as
unresolved and stays out of the joined set: this repo does not attach a
manager to a player because the names looked close.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage import research_sources as rs
from leaguepage.config import LEAGUES
from leaguepage.dfs_lab import KIND, SOURCE_KEY, SOURCE_NAME, snapshot_path
from leaguepage.fantasy_bot import snapshot_path as analytics_path

EXPORT_DIR = Path(os.environ.get(
    "DFS_LAB_EXPORT_DIR", r"C:\Users\Jonathan\DFS Tournament Lab\exports"))

EXPECTED_KIND = "dfs_lab_week_export"


def _shown(path: Path) -> str:
    """Repo-relative when it is in the repo, absolute when it is not."""
    root = Path(__file__).resolve().parent.parent
    try:
        return str(path.resolve().relative_to(root))
    except ValueError:
        return str(path)


KEEP = ("player_id", "dk_player_id", "name", "team", "opponent", "position",
        "roster_slots", "salary", "game_id", "kickoff_utc", "projections",
        "n_sources_priced", "disagreement_spread", "disagreement_relative",
        "availability", "scoring", "mflid", "fpid")


WEEKS = 22


def mfl_to_sleeper(season: str, week: int,
                   base_dir: Path | None = None) -> tuple[dict[str, str], int]:
    """(MyFantasyLeague id -> Sleeper id, analytics files read).

    A player id map is not a weekly fact, so any imported week answers it;
    the nearest week is read first only because it is the most complete.
    The file count comes back so the caller can tell "no analytics have
    been imported" from "the analytics carry no MFL ids", which are
    different problems with different fixes.
    """
    out: dict[str, str] = {}
    seen = 0
    order = sorted(range(1, WEEKS + 1), key=lambda w: (abs(w - week), w))
    for league in LEAGUES:
        for wk in order:
            path = analytics_path(league.slug, season, wk, base_dir)
            try:
                body = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            seen += 1
            for sleeper_id, row in (body.get("ids") or {}).items():
                mfl = str((row or {}).get("mfl_id") or "")
                if mfl:
                    out.setdefault(mfl, str(sleeper_id))
            if out:
                break
    return out, seen


def normalize(export: dict, bridge: dict[str, str]) -> dict:
    """The tool's shape in, this repo's shape out, ids resolved or reported."""
    slate = export.get("slate") or {}
    players, unresolved = [], list(export.get("unresolved") or [])
    joined = 0
    for row in (export.get("players") or []):
        kept = {k: row.get(k) for k in KEEP}
        mfl = str(row.get("mflid") or "")
        sleeper_id = bridge.get(mfl) if mfl else None
        if sleeper_id:
            kept["sleeper_id"] = sleeper_id
            joined += 1
        elif row.get("projections"):
            # Only worth reporting when he was priced AND projected: an
            # unprojected bench body nobody will write about is noise.
            unresolved.append({
                "source": "league-page join",
                "detail": f"{row.get('name')} ({row.get('team')}) has "
                          + (f"MFL id {mfl}, which no imported Fantasy Bot "
                             f"crosswalk knows" if mfl else "no MFL id"),
            })
        players.append(kept)
    warnings = list(export.get("warnings") or [])
    if (slate.get("mode") or "").upper() == "RETROSPECTIVE":
        warnings.append("This slate was exported after lock, so it is a record "
                        "of what was knowable rather than a live view.")
    inadmissible = [s.get("name") for s in (export.get("sources") or [])
                    if s.get("pregame_admissible") is False]
    if inadmissible:
        warnings.append("Sources excluded from every row: " + ", ".join(inadmissible))
    tool = export.get("tool") or {}
    return {
        "source": rs.header(
            SOURCE_KEY, SOURCE_NAME,
            retrieved_at=tool.get("built_at") or "",
            origin="DFS Tournament Lab dfs-lab export-week",
            tool_version=tool.get("commit"),
            note=f"DraftKings scoring; slate {slate.get('slate_id')}"),
        "kind": KIND,
        "season": str(slate.get("season") or ""), "week": slate.get("week"),
        "slate": slate, "as_of_cutoff": export.get("as_of_cutoff"),
        "scoring": export.get("scoring") or "draftkings",
        "sources": export.get("sources") or [],
        "coverage": {**(export.get("coverage") or {}), "players_joined": joined},
        "players": players, "unresolved": unresolved, "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--week", type=int, required=True)
    ap.add_argument("--season", default=None, help="defaults to the slate's own season")
    ap.add_argument("--from", dest="src", default=None,
                    help=f"the export file (default: under {EXPORT_DIR})")
    args = ap.parse_args()

    src = Path(args.src) if args.src else None
    if src is None:
        found = sorted(EXPORT_DIR.glob(f"*w{args.week:02d}*.json"))
        if not found:
            print(f"No DFS export for week {args.week} in {EXPORT_DIR}. Run its "
                  f"export-week first, or pass --from.", file=sys.stderr)
            return 2
        src = found[-1]
    try:
        export = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Cannot read {src}: {exc}", file=sys.stderr)
        return 2

    if export.get("kind") != EXPECTED_KIND:
        print(f"{src} is not a DFS week export (kind={export.get('kind')!r}). The "
              f"post-event review artifact is a different file.", file=sys.stderr)
        return 2
    slate = export.get("slate") or {}
    if slate.get("week") != args.week:
        print(f"{src} is week {slate.get('week')}, not week {args.week}. A slate "
              f"belongs to one week.", file=sys.stderr)
        return 2
    season = str(args.season or slate.get("season") or "")
    if not season:
        print("The export carries no season and none was given.", file=sys.stderr)
        return 2

    bridge, seen = mfl_to_sleeper(season, args.week)
    if not bridge:
        if not seen:
            print("No Fantasy Bot analytics have been imported for this season, so "
                  "no DFS row can be tied to a Sleeper player. Run "
                  "scripts/import_fantasy_bot.py first.", file=sys.stderr)
        else:
            print(f"{seen} imported Fantasy Bot snapshot(s) carry no MyFantasyLeague "
                  f"ids, which is the only bridge from a DraftKings row to a Sleeper "
                  f"player. Re-export from Fantasy Bot once its player crosswalk has "
                  f"been refreshed, import that, then run this again.", file=sys.stderr)
        return 3
    body = normalize(export, bridge)
    body["season"] = season
    out = snapshot_path(season, args.week)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8")
    print(f"Imported {len(body['players'])} priced players into {_shown(out)}; "
          f"{body['coverage']['players_joined']} joined to Sleeper ids, "
          f"{len(body['unresolved'])} unresolved.")
    for warning in body["warnings"]:
        print(f"  warning: {warning}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
