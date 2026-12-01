"""Print a league's history from the local database. No network.

Usage:
    .venv/Scripts/python.exe scripts/league_history.py --league disco
    .venv/Scripts/python.exe scripts/league_history.py --league disco h2h "Boutte" "Double TDs"
    .venv/Scripts/python.exe scripts/league_history.py --league disco book --season 2025 --top 5
    .venv/Scripts/python.exe scripts/league_history.py --league disco crosscheck

The default view is the same file the weekly packet writes to
generated/league_history.md. `h2h` takes two pieces of team names (any
part of the name, case-insensitive). `crosscheck` compares the archive's
Seasons Past ledger and its reconstructed seasons with Sleeper's results.

Past seasons come from `scripts/sync.py` (or `scripts/sync.py --history-only`).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage import league_history as lh
from leaguepage.config import get_league
from leaguepage.storage import Storage
from leaguepage.team_names import resolve_public_names

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _find(names: dict[str, dict], text: str) -> str:
    hits = [oid for oid, n in names.items() if text.casefold() in (n["name"] or "").casefold()]
    if len(hits) != 1:
        found = ", ".join(names[o]["name"] for o in hits) or "nobody"
        raise SystemExit(f"'{text}' matches {found}; give more of the team name")
    return hits[0]


def show_h2h(storage, league, current, a_text, b_text) -> None:
    games = lh.game_log(storage, league.league_id)
    names = lh.owner_names(storage, league.league_id, current)
    a, b = _find(names, a_text), _find(names, b_text)
    h = lh.head_to_head(games, a, b)
    print(f"{names[a]['name']} vs {names[b]['name']}: "
          f"{lh.record_str(h['record'])} ({len(h['meetings'])} meetings)")
    for g in h["meetings"]:
        print(f"  {g.result}  {lh.game_line(g, names)}")


def show_book(storage, league, current, season, top) -> None:
    games = lh.game_log(storage, league.league_id)
    names = lh.owner_names(storage, league.league_id, current)
    print(f"Record book: {season or 'all-time'}")
    for r in lh.record_book(games, season=season, top=top):
        print(f"\n{r['label']} ({r['definition']})")
        for g in r["entries"]:
            print(f"  {lh.game_line(g, names)}")


def show_crosscheck(storage, league, current) -> int:
    from leaguepage import archive_records, archive_results
    from leaguepage.editorial import confirmed_aliases, load_managers

    managers = load_managers()
    by_lower, by_canonical = {}, {}
    for m in managers.values():
        uid = m.get("sleeper_user_id")
        for alias in confirmed_aliases(m):
            if uid:
                by_lower.setdefault(alias.strip().lower(), uid)
                by_canonical.setdefault(archive_results.canonical(alias), uid)

    games = lh.game_log(storage, league.league_id)
    names = lh.owner_names(storage, league.league_id, current)
    finishes = lh.season_finishes(storage, league.league_id, games)

    def nm(oid):
        return (names.get(oid) or {}).get("name") or "-"

    problems = 0
    ledger = archive_records.season_ledger(storage, league)
    print("Seasons Past ledger (masthead) against Sleeper")
    if not ledger:
        print("  no ledger in this league's archive")
    for row in lh.ledger_crosscheck(ledger, finishes, by_lower):
        fin = row["sleeper"] or {}
        print(f"  {row['season']}: champion {row['champion']!r} {row['champion_check']} "
              f"(Sleeper: {nm(fin.get('champion'))}); last place {row['last_place']!r}: "
              f"toilet bowl {row['toilet_bowl_check']} (Sleeper: {nm(fin.get('toilet_bowl'))}), "
              f"regular-season last {row['regular_last_check']} "
              f"(Sleeper: {nm(fin.get('regular_last'))})")
        problems += row["champion_check"] == "DISAGREES"

    print("\nSeasons reconstructed from previews (archive_results) against Sleeper")
    recs = archive_results.season_results(storage, league)
    if not recs:
        print("  none for this league")
    for rec in recs:
        out = lh.reconstruction_crosscheck(rec, games, by_canonical)
        print(f"  {out['season']}: {len(out['agree'])} agree, {len(out['disagree'])} disagree, "
              f"{len(out['unchecked'])} unchecked, of {len(rec['results'])} recovered results")
        print(f"    names matched by confirmed alias: {', '.join(out['by_alias']) or 'none'}")
        if out["by_schedule"]:
            print("    names matched by schedule only (NOT confirmed aliases): "
                  + ", ".join(f"{n} -> {nm(out['pinned'][n])}" for n in out["by_schedule"]))
        for n in out["contradictions"]:
            print(f"    CONTRADICTION: no Sleeper account fits every week {n!r} is paired")
        for r, g in out["disagree"]:
            what = (f"Sleeper: {g.points:.2f}-{g.opp_points:.2f}" if g else
                    "these two did not play each other that week on Sleeper")
            print(f"    DISAGREES week {r['week']}: archive says {r['winner']} beat "
                  f"{r['loser']}; {what}")
        problems += len(out["disagree"]) + len(out["contradictions"])
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--league", required=True, help="league slug: disco | surfeit")
    parser.add_argument("view", nargs="?", default="summary",
                        choices=["summary", "h2h", "book", "crosscheck"])
    parser.add_argument("teams", nargs="*", help="h2h: two pieces of team names")
    parser.add_argument("--season", help="book: one season (default all-time)")
    parser.add_argument("--top", type=int, default=3, help="book: entries per record")
    args = parser.parse_args()

    league = get_league(args.league)
    with Storage() as storage:
        current = {rid: v["name"] for rid, v in resolve_public_names(storage, league).items()}
        if args.view == "h2h":
            if len(args.teams) != 2:
                parser.error("h2h needs two team names")
            show_h2h(storage, league, current, *args.teams)
        elif args.view == "book":
            show_book(storage, league, current, args.season, args.top)
        elif args.view == "crosscheck":
            return show_crosscheck(storage, league, current)
        else:
            print(lh.history_md(storage, league.league_id, display_name=league.display_name,
                                current_names=current), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
