"""Import a Fantasy Bot league-evidence export into refdata/analytics/.

Fantasy Bot answers the season-long questions about these two leagues, and
League Page does not recompute any of them. Its export command writes one
JSON file per league per week; this copies that file in, normalized to the
shapes `leaguepage/fantasy_bot.py` reads, with provenance attached.

    # in Fantasy Bot
    .venv/Scripts/python.exe scripts/export_league_evidence.py --league disco --week 3

    # here
    .venv/Scripts/python.exe scripts/import_fantasy_bot.py --league disco --week 3

Nothing here runs Fantasy Bot, reads its database or imports its code: the
only coupling is that one documented file. Two things are deliberately
dropped on the way in. Its fantasy team names, because League Page has its
own confirmed public names and a manager who set their Sleeper team name to
their own handle would otherwise walk one in. And its recommendations,
which are advice to a manager rather than evidence for a newspaper.

Snapshots are git-tracked, like the reference ranks, so a claim published
in week 3 can still be traced in week 12.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage import research_sources as rs
from leaguepage.config import get_league
from leaguepage.fantasy_bot import KIND, SOURCE_KEY, SOURCE_NAME, snapshot_path

EXPORT_DIR = Path(os.environ.get(
    "FANTASY_BOT_EXPORT_DIR",
    r"C:\Users\Jonathan\Fantasy Bot\data\exports\league_evidence"))

EXPECTED_KIND = "fantasy_bot_league_evidence"


def _shown(path: Path) -> str:
    """Repo-relative when it is in the repo, absolute when it is not."""
    root = Path(__file__).resolve().parent.parent
    try:
        return str(path.resolve().relative_to(root))
    except ValueError:
        return str(path)


def _find(export_dir: Path, league_id: str, week: int) -> Path | None:
    """The newest export of THIS league's week, by the id inside the file."""
    for path in sorted(export_dir.glob(f"*week-{week:02d}.json"), reverse=True):
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if (str((body.get("league") or {}).get("sleeper_league_id") or "")
                == str(league_id) and body.get("week") == week):
            return path
    return None


def _pct(value) -> float | None:
    """Fantasy Bot reports percentiles 0-100; everything here is 0-1."""
    return None if value is None else round(float(value) / 100.0, 4)


def _need(row: dict) -> dict:
    return {"position": row.get("group"), "severity": row.get("label"),
            "weakest_starter": row.get("weakest_starter"),
            "weakest_starter_proj": row.get("weakest_starter_proj"),
            "reasons": list(row.get("reasons") or [])}


def normalize(export: dict, league_slug: str) -> dict:
    """The tool's shape in, this repo's shape out.

    Every translation lives here, so a change in the export means a change
    in one file rather than in every brief that reads it.
    """
    teams = {}
    for rid, row in (export.get("teams") or {}).items():
        teams[str(rid)] = {
            "status_label": row.get("status_label"),
            "record": row.get("record"),
            "projected_points": row.get("projected_starters_points"),
            "strength_percentile": _pct(row.get("roster_strength_percentile")),
            "needs": [_need(n) for n in (row.get("needs") or [])],
            "optimal_lineup": row.get("optimal_lineup") or [],
            "unfilled_slots": row.get("unfilled_slots") or [],
            "lineup_leverage": row.get("lineup_leverage"),
            "matchup": row.get("matchup"),
        }
    players = {}
    for pid, row in (export.get("players") or {}).items():
        players[str(pid)] = {
            "name": row.get("name"), "position": row.get("position"),
            "nfl_team": row.get("nfl_team"), "roster_id": row.get("roster_id"),
            "lineup_slot": row.get("lineup_slot"),
            "value": row.get("value"), "rank": row.get("rank"),
            "positional_rank": row.get("positional_rank"),
            "percentile": _pct(row.get("percentile")),
            "projected_points": row.get("projected_points_week"),
            "injury_status": row.get("injury_status"),
            "bye_week": row.get("bye_week"),
            "market_trend": row.get("market_trend"),
            "disagreement": row.get("source_disagreement"),
            "role": row.get("role"),
        }
    warnings = [f"{feature} unavailable: {why}"
                for feature, why in sorted((export.get("suppressed_features") or {}).items())]
    tool = export.get("tool") or {}
    return {
        "source": rs.header(
            SOURCE_KEY, SOURCE_NAME,
            retrieved_at=tool.get("generated_at") or "",
            origin="Fantasy Bot scripts/export_league_evidence.py",
            tool_version=tool.get("commit"),
            note=(export.get("league") or {}).get("scoring")),
        "kind": KIND, "league_slug": league_slug,
        "season": str(export.get("season") or ""), "week": export.get("week"),
        "league": {k: v for k, v in (export.get("league") or {}).items()
                   if k in ("sleeper_league_id", "kind", "scoring", "superflex",
                            "value_currency", "teams", "effective_size")},
        "sources": [{"name": s.get("name"), "fetched_at": s.get("fetched_at"),
                     "state": s.get("label"), "detail": s.get("detail")}
                    for s in (export.get("sources") or [])],
        "replacement": export.get("replacement"),
        "teams": teams, "players": players, "ids": export.get("ids") or {},
        "caveats": [c.get("text") if isinstance(c, dict) else str(c)
                    for c in (export.get("caveats") or [])],
        "warnings": warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--league", required=True, help="league slug, e.g. disco")
    ap.add_argument("--week", type=int, required=True)
    ap.add_argument("--season", default=None, help="defaults to the export's own season")
    ap.add_argument("--from", dest="src", default=None,
                    help=f"the export file (default: under {EXPORT_DIR})")
    args = ap.parse_args()

    league = get_league(args.league)
    src = Path(args.src) if args.src else None
    if src is None:
        # Matched on the Sleeper league id inside the file, not the file
        # name: the two repos slug the same league differently, and the id
        # is the thing that cannot be ambiguous.
        src = _find(EXPORT_DIR, league.league_id, args.week)
        if src is None:
            print(f"No Fantasy Bot export for this league's week {args.week} in "
                  f"{EXPORT_DIR}.\nRun its export first, or pass --from.",
                  file=sys.stderr)
            return 2
    try:
        export = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Cannot read {src}: {exc}", file=sys.stderr)
        return 2

    if export.get("kind") != EXPECTED_KIND:
        print(f"{src} is not a Fantasy Bot league-evidence export "
              f"(kind={export.get('kind')!r}).", file=sys.stderr)
        return 2
    exported_id = str((export.get("league") or {}).get("sleeper_league_id") or "")
    if exported_id and exported_id != str(league.league_id):
        print(f"{src} is league {exported_id}, not {league.slug} "
              f"({league.league_id}). Refusing to file another league's "
              f"analytics under this one.", file=sys.stderr)
        return 2
    if export.get("week") != args.week:
        print(f"{src} is week {export.get('week')}, not week {args.week}.",
              file=sys.stderr)
        return 2

    body = normalize(export, league.slug)
    season = args.season or body["season"]
    if not season:
        print("The export carries no season and none was given.", file=sys.stderr)
        return 2
    body["season"] = str(season)
    out = snapshot_path(league.slug, str(season), args.week)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(body, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    print(f"Imported {len(body['players'])} players and {len(body['teams'])} teams "
          f"into {_shown(out)}")
    for warning in body["warnings"]:
        print(f"  warning: {warning}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
