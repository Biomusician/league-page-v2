"""Give every matchup draft on disk the matchup_state row its slug deserves.

    .venv/Scripts/python.exe scripts/claim_matchup_drafts.py            # dry run
    .venv/Scripts/python.exe scripts/claim_matchup_drafts.py --apply

A row is minted when the packet builds and when a preview is approved. A
draft written under a slug before either happened has no row, so the next
Sleeper rename computes a new slug and the Desk opens an empty file beside
his words. This maps each draft directory to the two rosters that played
-- by the slug's spellings today, or by the one side that still resolves,
since a roster plays one game a week -- and writes the row under the
draft's own slug. A game that already has a row under a slug with no
draft of its own is re-homed to the directory with his words in it. It
prints the plan first and applies nothing without `--apply`; nothing
under editorial/ or published/ is touched.

The slug-keyed table this replaced (`matchup_state_legacy`) was carried
across by the re-key script on 2026-09-24 and dropped; that script lives
in the history at commit 1be934b.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leaguepage.config import EDITORIAL_DIR, LEAGUES, get_league, week_of  # noqa: E402
from leaguepage.matchup_analysis import analyze_week  # noqa: E402
from leaguepage.storage import Storage  # noqa: E402


def _pairs_by_slug(storage: Storage, league, week: int) -> dict[str, tuple[int, int]]:
    """Every slug form a game may have had this week -> its roster pair.

    Today's computed slug, plus every `roster-N-vs-...` and `...-vs-roster-N`
    spelling the game would have had while either side was unnamed, plus the
    two-sided placeholder.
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


def _draft_slugs() -> list[tuple[str, str, int, str]]:
    """(league_slug, season, week, slug) for every draft on disk."""
    known = {lg.slug for lg in LEAGUES}
    out = []
    for draft in sorted(EDITORIAL_DIR.glob("*/*/week-*/matchups/*/draft.md")):
        slug_dir = draft.parent
        week_dir = slug_dir.parent.parent
        league_slug, season = week_dir.parent.name, week_dir.parent.parent.name
        week = week_of(week_dir.name)
        if week is None or league_slug not in known:
            continue
        out.append((league_slug, season, week, slug_dir.name))
    return out


def _pair_for_slug(storage: Storage, league, week: int, slug: str,
                   cache: dict) -> tuple[int, int] | None:
    """The two rosters a draft directory's slug names, or None.

    Every spelling `_pairs_by_slug` knows first. Failing that one side is
    enough: a roster plays one game a week, so a slug whose other half was
    minted from a name that has since changed still names the game.
    """
    key = (league.slug, week)
    if key not in cache:
        cache[key] = _pairs_by_slug(storage, league, week)
    pairs = cache[key]
    if slug in pairs:
        return pairs[slug]
    sides = slug.split("-vs-")
    if len(sides) != 2:
        return None
    by_side: dict[str, tuple[int, int]] = {}
    for known, pair in pairs.items():
        for side in known.split("-vs-"):
            by_side.setdefault(side, pair)
    found = {by_side[s] for s in sides if s in by_side}
    return found.pop() if len(found) == 1 else None


def plan_claims(storage: Storage) -> tuple[list[dict], list[tuple]]:
    """(rows to write, drafts that name no game that week)."""
    rows, orphans, cache = [], [], {}
    for league_slug, season, week, slug in _draft_slugs():
        league = get_league(league_slug)
        pair = _pair_for_slug(storage, league, week, slug, cache)
        if pair is None:
            orphans.append((league_slug, season, week, slug))
            continue
        base = {"league_slug": league_slug, "season": season, "week": week,
                "roster_lo": pair[0], "roster_hi": pair[1], "slug": slug}
        row = storage.get_matchup_state(league_slug=league_slug, season=season,
                                        week=week, roster_ids=pair)
        if row is None:
            rows.append({**base, "action": "mint", "was": None})
        elif row["slug"] != slug and not _has_draft(league, season, week, row["slug"]):
            rows.append({**base, "action": "reslug", "was": row["slug"],
                         "selected_angle_id": row.get("selected_angle_id")})
    return rows, orphans


def apply_claims(storage: Storage, rows: list[dict]) -> None:
    """Write the plan. Idempotent: a claimed draft plans nothing next time."""
    with storage.transaction():
        for r in rows:
            pair = (r["roster_lo"], r["roster_hi"])
            if r["action"] == "mint":
                storage.set_matchup_state(league_slug=r["league_slug"], season=r["season"],
                                          week=r["week"], roster_ids=pair, slug=r["slug"])
                continue
            storage._conn.execute(
                "UPDATE matchup_state SET slug=? WHERE league_slug=? AND season=? "
                "AND week=? AND roster_lo=? AND roster_hi=?",
                (r["slug"], r["league_slug"], r["season"], r["week"], *pair))
            # An angle id is `<slug>:<kind>`; the row owns one slug, so the
            # chosen angle is re-homed under it.
            prefix, _, kind = (r.get("selected_angle_id") or "").partition(":")
            if kind and prefix != r["slug"]:
                storage.set_matchup_state(league_slug=r["league_slug"], season=r["season"],
                                          week=r["week"], roster_ids=pair,
                                          selected_angle_id=f"{r['slug']}:{kind}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    with Storage() as s:
        rows, orphans = plan_claims(s)
        print(f"{len(rows)} draft(s) to claim, {len(orphans)} orphan(s)\n")
        for r in rows:
            was = f" (row was {r['was']})" if r["was"] else ""
            print(f"{r['action']:6} {r['league_slug']} {r['season']} wk{r['week']} "
                  f"{r['roster_lo']}-{r['roster_hi']}  slug={r['slug']}{was}")
        for o in orphans:
            print(f"ORPHAN {o[0]} {o[1]} wk{o[2]} {o[3]}: names no game that week; left alone")
        if not args.apply:
            print("\ndry run; re-run with --apply to write")
            return 0
        apply_claims(s, rows)
        print(f"\nclaimed {len(rows)} draft(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
