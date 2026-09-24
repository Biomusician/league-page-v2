"""Carry slug-keyed matchup_state rows across to the roster-pair key.

    .venv/Scripts/python.exe scripts/rekey_matchup_state.py            # dry run
    .venv/Scripts/python.exe scripts/rekey_matchup_state.py --apply

Opening the database after the schema change renames the old table to
`matchup_state_legacy` and creates the new one empty. This script reads the
legacy rows, works out which two rosters each slug named -- from the week's
Sleeper matchups, by the team slugs the packet computed on the day -- and
writes them into the new table. It prints every mapping first and applies
nothing without `--apply`.

Duplicates: two legacy rows for the same pair are one row afterwards. The
slug kept is the one that has a draft on disk (that directory is where his
words are); the intent columns are merged, an older row's value filling a
gap in the newer one. Orphans that name no pair the week played are listed
and left in the legacy table. Nothing under published/ or editorial/ is
touched, and the legacy table is never dropped here.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.config import EDITORIAL_DIR, LEAGUES, get_league  # noqa: E402
from leaguepage.matchup_analysis import analyze_week  # noqa: E402
from leaguepage.storage import Storage  # noqa: E402

INTENT = ("selected_angle_id", "custom_angle", "angle_note",
          "prominence_override", "revision_requests", "covered_sha")


def _pairs_by_slug(storage: Storage, league, week: int) -> dict[str, tuple[int, int]]:
    """Every slug form a game may have had this week -> its roster pair.

    Today's computed slug, plus every `roster-N-vs-...` and `...-vs-roster-N`
    spelling the game would have had while either side was unnamed, plus the
    two-sided placeholder. That covers every way the packet has ever named a
    game; what it cannot cover is a slug built from a Sleeper name that has
    since changed on BOTH sides, which is reported as an orphan.
    """
    analysis = analyze_week(storage, league, week)
    out: dict[str, tuple[int, int]] = {}
    if not analysis:
        return out
    teams = {t["roster_id"]: t for t in analysis["teams"].values()}
    for m in analysis["matchups"]:
        a, b = m["teams"]
        ra, rb = a["roster_id"], b["roster_id"]
        pair = tuple(sorted((ra, rb)))
        sa, sb = teams[ra]["team_slug"], teams[rb]["team_slug"]
        for left in (sa, f"roster-{ra}"):
            for right in (sb, f"roster-{rb}"):
                out[f"{left}-vs-{right}"] = pair
    return out


def _has_draft(league, season: str, week: int, slug: str) -> bool:
    return (EDITORIAL_DIR / season / league.slug / f"week-{week:02d}"
            / "matchups" / slug / "draft.md").exists()


def plan(storage: Storage) -> tuple[list[dict], list[dict]]:
    """(rows to write, orphans)."""
    legacy = [dict(r) for r in storage._conn.execute(
        "SELECT * FROM matchup_state_legacy ORDER BY updated_at").fetchall()]
    by_target: dict[tuple, dict] = {}
    orphans = []
    cache: dict[tuple, dict[str, tuple[int, int]]] = {}
    for row in legacy:
        league = get_league(row["league_slug"])
        week = int(row["week"])
        key = (league.slug, week)
        if key not in cache:
            cache[key] = _pairs_by_slug(storage, league, week)
        pair = cache[key].get(row["matchup_slug"])
        if pair is None:
            orphans.append(row)
            continue
        target = (row["league_slug"], row["season"], week, *pair)
        merged = by_target.get(target)
        if merged is None:
            by_target[target] = {
                "league_slug": row["league_slug"], "season": row["season"],
                "week": week, "roster_lo": pair[0], "roster_hi": pair[1],
                "slug": row["matchup_slug"], "from": [row["matchup_slug"]],
                **{k: row.get(k) for k in INTENT}}
            continue
        # a duplicate: the slug with a draft wins the name, later rows win
        # a field only where the earlier row had none
        merged["from"].append(row["matchup_slug"])
        if (_has_draft(league, row["season"], week, row["matchup_slug"])
                and not _has_draft(league, row["season"], week, merged["slug"])):
            merged["slug"] = row["matchup_slug"]
        for k in INTENT:
            if merged.get(k) in (None, "") and row.get(k) not in (None, ""):
                merged[k] = row[k]
    for r in by_target.values():
        # An angle id is `<slug>:<kind>`, minted under the slug the game had
        # that day. The row owns one slug now, so the chosen angle is
        # re-homed under it; left as it was, the Desk would find nothing
        # selected on every game whose name had changed.
        prefix, _, kind = (r.get("selected_angle_id") or "").partition(":")
        if kind and prefix != r["slug"]:
            r["selected_angle_id"] = f"{r['slug']}:{kind}"
    return list(by_target.values()), orphans


def apply(storage: Storage, rows: list[dict]) -> None:
    """Write the plan. Idempotent: a row already carried across keeps its
    slug and takes the planned intent again."""
    with storage.transaction():
        for r in rows:
            storage.set_matchup_state(
                league_slug=r["league_slug"], season=r["season"], week=r["week"],
                roster_ids=(r["roster_lo"], r["roster_hi"]), slug=r["slug"],
                **{k: r[k] for k in INTENT if r.get(k) not in (None, "")})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    with Storage() as s:
        have_legacy = s._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='matchup_state_legacy'"
        ).fetchone()
        if not have_legacy:
            print("no matchup_state_legacy table: nothing to re-key")
            return 0
        rows, orphans = plan(s)
        print(f"{len(rows)} row(s) to write, {len(orphans)} orphan(s)\n")
        for r in rows:
            merged = f"  (merged from {', '.join(r['from'])})" if len(r["from"]) > 1 else ""
            intent = {k: r[k] for k in INTENT if r.get(k) not in (None, "")}
            print(f"{r['league_slug']} {r['season']} wk{r['week']} "
                  f"{r['roster_lo']}-{r['roster_hi']}  slug={r['slug']}{merged}")
            if intent:
                print(f"    {json.dumps({k: (v if k != 'covered_sha' else v[:8]) for k, v in intent.items()}, ensure_ascii=False)}")
        for o in orphans:
            print(f"ORPHAN {o['league_slug']} {o['season']} wk{o['week']} {o['matchup_slug']}: "
                  "names no game this week; left in matchup_state_legacy")
        if not args.apply:
            print("\ndry run; re-run with --apply to write")
            return 0
        apply(s, rows)
        print(f"\nwrote {len(rows)} row(s); matchup_state_legacy kept")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
