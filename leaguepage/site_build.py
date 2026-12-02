"""Static public site builder — the deployable artifact.

Renders dist/ (or any out_dir) from local data at build time: no server, no
API keys, no page-view Sleeper calls. Published issues render ONLY from the
frozen snapshots in published/, so rebuilds never mutate an already-published
issue. The Commissioner's Desk, editorial packets, evidence, notes, and the
local DB never enter the output; audit_output() verifies that.

URL scheme (clean, bookmarkable, static-host friendly):
    /                      index.html            league selector
    /{league}/             .../index.html        front page (latest issue)
    /{league}/matchups/    Common Tactical Picture (current week)
    /{league}/standings/ /power/ /teams/ /transactions/ /draft/ /black-box/ /archive/
    /{league}/team/{slug}/
    /{league}/archive/issue/{slug}/             imported historical issue
    /{league}/{season}/{issue_key}/              issue permalinks
"""
from __future__ import annotations

import json
import re
import shutil
from collections import defaultdict
from html import escape as html_escape
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from leaguepage.config import (DIST_DIR, LEAGUES, PUBLISHED_DIR, SITE_URL, STATIC_DIR,
                               SUPPORT_LABEL, SUPPORT_URL,
                               TEMPLATES_DIR, League, week_of, issue_label)
from leaguepage.privacy import (ALWAYS_FORBIDDEN, MIN_HANDLE_LEN, PRIVATE_PATTERNS,
                                handle_re, published_matcher)
from leaguepage import (archive as _archive, last_week, matchup_identity, named_in,
                       prose, provenance, publish)
from leaguepage.draft_value import SKILL_POSITIONS
from leaguepage.editorial import load_coalitions
from leaguepage.matchup_analysis import (COMPLETE, IN_PROGRESS, all_play, analyze_week,
                                         derived_records, season_efficiency,
                                         week_states, weekly_scores)
from leaguepage.matchup_packet import compute_week, week_dir
from leaguepage.matchup_view import build_matchup_views, view_for_roster
from leaguepage.publish import BLOCKED_MARKERS, strip_editorial_comments
from leaguepage.force_flow_history import (PERSISTENT_TAB_MODULES, move_unit,
                                           moves_that_mattered)
from leaguepage.storage import Storage
from leaguepage.team_analytics import lineup_slots
from leaguepage.team_names import resolve_public_names

FLAGS = {"France": "\U0001F1EB\U0001F1F7", "United Kingdom": "\U0001F1EC\U0001F1E7",
         "Japan": "\U0001F1EF\U0001F1F5", "Sweden": "\U0001F1F8\U0001F1EA"}

# Roughly how much lede the front page can carry before the module built
# for the thirty-second reader falls past the fold. Whole paragraphs only:
# a lede is a paragraph, and truncating one mid-sentence would be editing
# his writing rather than choosing how much of it to show.
LEDE_BUDGET = 450


def _lede(paras: list[str]) -> str:
    """As much of the Lowdown's opening as the front page can carry.

    This used to be a flat `paras[:2]`, and in the published Disco Week 1
    the second paragraph is the colophon about ChatGPT, Claude Code and
    Vercel -- so build tooling occupied the most valuable prose slot on
    the site and pushed "This week in 30 seconds" to y=904 against a
    900px fold. A budget rather than a count, because a short opening
    paragraph should still be allowed to bring the next one with it.
    """
    kept, total = [], 0
    for p in paras:
        if kept and total + len(p) > LEDE_BUDGET:
            break
        kept.append(p)
        total += len(p)
    return "\n\n".join(kept)


def _hook_of(paragraph: str) -> str | None:
    """The first sentence of the Lowdown, as plain text.

    This is what a link pasted into the league chat shows underneath the
    title, and it was "Week 01 of DISCO CHAT." on every issue -- a string
    that tells twelve people nothing about whether to click. The
    Commissioner's own opening sentence is the best hook available and it
    is already written; it just was not being used.
    """
    from leaguepage.receipts import _sentences

    found = _sentences(paragraph)
    text = (found[0] if found else re.sub(r"\s+", " ", paragraph)).strip()
    if len(text) <= 110:
        return text or None
    return text[:107].rsplit(" ", 1)[0] + "\u2026"


def _issue_description(ctx: dict, league) -> str:
    """A shared issue link should show its own headline, not the league name."""
    head = (ctx.get("headline") or "").strip()
    label = ctx.get("issue_label") or "Issue"
    # No headline in the Lowdown -- the normal case, and the reason every
    # weekly issue previewed in the league chat as "Week 01 of DISCO CHAT."
    # His own opening sentence is the better hook and is already written.
    #
    # The week and the league stay appended either way. Both leagues'
    # Week 1 Lowdowns open with the same sentence, so a bare hook would
    # have previewed identically in two different group chats.
    lead = head or (ctx.get("hook") or "").strip()
    if lead:
        return f"{lead} \u2014 {label}, {league.display_name}."
    return f"{label} of {league.display_name}."


def _home_description(league, front: dict | None, latest: dict | None,
                      weeks_played: int, week: int) -> str:
    """What a link to the league home shows in the group chat.

    His own opening sentence from the newest published issue, verbatim.
    The front page's curated lead came first here, and for four weeks the
    chat card read "Double TDs (Double) took James Conner": a machine
    line grading a peer's draft pick, stale since August. Never from an
    unpublished preview build. Falling back to a generic line is fine;
    inventing one is not."""
    if latest and not latest.get("preview"):
        hook = (latest.get("hook") or "").strip()
        if hook:
            return f"{hook} \u00b7 {league.display_name}, {_through(weeks_played)}."
        head = (latest.get("headline") or "").strip()
        if head:
            return f"{head} \u00b7 {league.display_name}."
    lead = ((front or {}).get("lead") or {})
    hook = (lead.get("headline") or "").strip()
    if hook:
        return f"{hook} \u00b7 {league.display_name}, {_through(weeks_played)}."
    return (f"{league.display_name}: the week read through synced data, "
            f"{_through(weeks_played)}.")


def _draft_description(league, analysis: dict | None) -> str:
    picks = len((analysis or {}).get("picks") or [])
    if not picks:
        return f"The {league.display_name} draft board."
    return (f"All {picks} {league.display_name} picks against the consensus "
            f"board, with every reach and every value on the record.")


def _own_stake(lv: dict | None, names: dict[int, str], next_card) -> dict | None:
    """What this week's own game is worth to this team, or nothing.

    A manager who is 90% in whatever happens has no stake on Sunday, and
    saying so is more useful than printing a number that will not move.
    """
    if not lv or not lv["material"]:
        return None
    from leaguepage.leverage import describe_stake
    from leaguepage.team_analytics import format_odds

    return {"if_win": format_odds(lv["if_win"]), "if_lose": format_odds(lv["if_lose"]),
            "opponent": names.get(lv["opponent"], ""),
            "verdict": describe_stake(lv["if_win"], lv["if_lose"]),
            "anchor": (next_card or {}).get("anchor")}


def _archive_label(item: dict) -> str:
    """What to call an archived issue on a listing.

    The indexed season and week, because they are what the file declares and
    what the listing is sorted and grouped by. A title that says a different
    year is preserved next to this, never in place of it.
    """
    season, week = item.get("season"), item.get("week")
    if season and week:
        return f"{season} · Week {week}"
    if season:
        return f"{season} · {item.get('title') or 'issue'}"
    return item.get("title") or "archive issue"


def _archive_depth(storage: Storage, league: League) -> dict | None:
    """How much league history is on file, and a door into it.

    The Black Box was six rows restating pages a reader had already seen,
    with no link on any of them. The corpus behind it is the most
    distinctive thing this site has.
    """
    scope = {"disco": ("disco", "daddy"), "surfeit": ()}.get(league.slug, ())
    items = [i for key in scope for i in storage.list_archive_issues(key)]
    if not items:
        return None
    seasons = sorted({i["season"] for i in items if i.get("season")})
    return {"issues": len(items),
            "first": seasons[0] if seasons else None,
            "last": seasons[-1] if seasons else None}


def _through(weeks_played: int) -> str:
    """'through week 6' / 'before a game has been played'."""
    if not weeks_played:
        return "before a game has been played"
    return f"through week {weeks_played}"


# The mark a shared link shows. Both are already in the deployed assets and
# both clear the 300x157 floor a preview card needs.
OG_IMAGES = {
    "disco": ("disco-logo-light.png", 800, 300),
    "surfeit": ("surfeit-badge.png", 560, 528),
}

AWARD_NAMES = {
    "shame": "Shame! Shame! Shame!", "manager-of-the-week": "Manager of the Week",
    "galaxy-brain": "Galaxy Brain", "hard-luck-bastard": "Hard-Luck Bastard",
    "waiver-wire-heist": "Waiver Wire Heist", "faab-arsonist": "FAAB Arsonist",
    "upset-of-the-week": "Upset of the Week", "mercy-rule": "Mercy Rule",
    "escape-artist": "Escape Artist", "benchwarmer-memorial": "Benchwarmer Memorial",
    "biggest-reach": "Biggest Reach", "best-value": "Best Value",
    "draft-crusher": "Draft Crusher",
    "most-aggressive-construction": "Most Aggressive Construction",
    "most-interesting-strategy": "Most Interesting Strategy",
    "most-likely-to-age-badly": "Most Likely to Age Badly",
}


def _render_md(text: str) -> str:
    return prose.render(strip_editorial_comments(text))


def _env() -> Environment:
    return Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=True)


def _write(out_dir: Path, rel: str, html: str, pages: list[str]) -> None:
    path = out_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    pages.append(rel)


def _redirect_html(href: str) -> str:
    """A static redirect: no server config, works on any host.

    It carries no archive prose, not even the issue title, so the stub
    stays outside the verbatim exemption the real page relies on."""
    safe = html_escape(href, quote=True)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta http-equiv="refresh" content="0; url={safe}">'
            f'<link rel="canonical" href="{safe}"><meta name="robots" content="noindex">'
            f'<title>This issue moved</title></head><body>'
            f'<p>This issue moved. <a href="{safe}">Open it here</a>.</p>'
            f'</body></html>\n')


def _published_previews(snap: dict | None, week: int) -> tuple[dict, list[str]]:
    """(matchup key -> published preview, headings that could not be placed).

    `snap` is the week's issue as `_load_snapshots` already holds it -- the
    LATEST revision, so a correction reaches the board the same way it
    reaches the issue page, with its identity filled in -- and None before
    publication. Nothing is written back and nothing in the snapshot is
    altered, and today's names are not consulted.
    """
    if not snap:
        return {}, []
    return matchup_identity.previews_from_snapshot(snap, week)


def _load_snapshots(league: League, published_dir: Path,
                    notes: list[str] | None = None) -> list[dict]:
    """One entry per issue, rendering the LATEST revision of it.

    Corrections are additive files (`draft.r2.json` beside `draft.json`), so
    an issue is a family: the original is the record of what shipped that
    day, the newest revision is what readers see, and the correction history
    travels with it for the 'Updated …' line.

    A file published before snapshots froze identity gets its `teams` and
    `matchups` from `published/legacy_identity.json`, in memory and never
    on disk; `notes` collects the one thing that can go wrong with that."""
    from leaguepage import legacy_identity

    root = published_dir / league.slug
    families: dict[tuple[str, str], list[dict]] = {}
    identity = legacy_identity.load(published_dir)
    if root.exists():
        for p in sorted(root.rglob("*.json")):
            try:
                snap = json.loads(p.read_text(encoding="utf-8"))
            except ValueError as exc:
                # Named, and fatal. Skipping would drop an issue from the
                # public site in silence; a bare JSONDecodeError did not
                # say which of a hundred files it meant.
                raise RuntimeError(
                    f"published snapshot {p} is not valid JSON ({exc}); "
                    "a publish that stops halfway cannot leave this since the "
                    "atomic write, so something else wrote here") from exc
            snap, note = legacy_identity.apply(snap, p, identity, published_dir=published_dir)
            if note and notes is not None:
                notes.append(note)
            key = (snap["season"], snap.get("revises") or snap["issue_key"])
            families.setdefault(key, []).append(snap)
    snaps = []
    for (season, issue_key), family in families.items():
        family.sort(key=lambda s: int(s.get("revision") or 1))
        snap = dict(family[-1])
        snap["issue_key"] = issue_key
        snap["href"] = f"{season}/{issue_key}/index.html"
        snap["revisions"] = [
            {"revision": int(s.get("revision") or 1),
             "at": (s.get("revised_at") or s.get("published_at") or "")[:10],
             "note": s.get("revision_note")}
            for s in family[1:]
        ]
        snaps.append(snap)
    # newest first: season desc, weekly issues over draft, week number desc
    def _key(s):
        wk = s["issue_key"]
        return (s["season"], 1 if wk.startswith("week-") else 0, wk)
    snaps.sort(key=_key, reverse=True)
    return snaps


def _strip_duplicate_heading(content_md: str, title: str) -> str:
    """Drop a leading markdown heading that just repeats the module title."""
    lines = content_md.lstrip().splitlines()
    if lines and re.match(rf"#+\s*{re.escape(title)}\s*$", lines[0], re.I):
        return "\n".join(lines[1:]).lstrip()
    return content_md


def preview_snapshot(storage: Storage, league: League, season: str, issue_key: str,
                     *, base_dir: Path | None = None, week: int | None = None) -> dict:
    """An unpublished issue in the exact shape a frozen snapshot has.

    The Commissioner's preview and the published page must not be two
    renderers that happen to look alike, so they are not: this builds the
    same dict `published/**/*.json` holds, and both paths hand it to
    `_issue_ctx` and `public/issue_page.html`. Provenance is included
    because a preview that hides the labels is not a preview of the page.
    """
    from leaguepage.issue_builder import assemble_issue

    if week is None:
        week = week_of(issue_key)
    assembled = assemble_issue(storage, league, season, issue_key,
                               base_dir=base_dir, week=week)
    sections = [
        {"module_key": s["module_key"], "title": s["title"],
         "content_md": strip_editorial_comments(s["content_md"]).strip(),
         "credit": "by the Commissioner" if s["module_key"] == "lowdown" else None,
         "provenance": provenance.section_state(
             storage, league_slug=league.slug, season=season, issue_key=issue_key,
             section=s["module_key"], text=s["content_md"]),
         "approved": s.get("approved"),
         }
        for s in assembled["sections"] if s["kind"] != "auto" and s.get("content_md")
    ]
    from leaguepage.team_names import frozen_teams

    return {"league": league.slug, "season": season, "issue_key": issue_key,
            "issue_label": issue_label(issue_key),
            "published_at": None, "sections": sections,
            "teams": frozen_teams(storage, league),
            "href": f"{season}/{issue_key}/index.html",
            "warnings": assembled["warnings"], "theme": assembled.get("theme")}


def _live_strip(cards: list[dict], week: int, final: bool) -> dict | None:
    """The current week's board, compressed, for the issue that covers it.

    The issue's previews are the record of what he wrote; the board is
    where the games stand. Putting the second beside the first, marked,
    is how the two roles stay visible on the one page a reader opens for
    the week."""
    if not cards:
        return None
    return {"week": int(week), "final": bool(final),
            # A score only once the game is over; a Thursday-night partial
            # beside "in progress" reads as a final to a reader.
            "cards": [{"anchor": c["anchor"], "names": c["names"],
                       "records": c["records"],
                       "score": c["score"] if c.get("final") else None} for c in cards]}


def _issue_ctx(snap: dict, *, preview: bool = False, live: dict | None = None) -> dict:
    sections = []
    for s in snap["sections"]:
        # Force Flow became a standing tab. An issue that carried it as a
        # section still holds that prose in its immutable snapshot, and the
        # tab reads the selections behind it; the archived issue does not
        # reprint it. A presentation rule, applied at render time, so no
        # published file is ever rewritten to achieve it.
        if s["module_key"] in PERSISTENT_TAB_MODULES:
            continue
        html = _render_md(_strip_duplicate_heading(s["content_md"], s["title"]))
        if s["module_key"] == matchup_identity.CTP_MODULE:
            # Each preview heading gets the id its game carries everywhere
            # else, so a reader can be sent to his own game rather than to
            # the top of nineteen screens. Render-time only: the frozen
            # prose is untouched.
            html = named_in.add_heading_ids(html, snap.get("matchups") or [])
        sections.append({
            "anchor": s["module_key"],
            "title": s["title"],
            "credit": s.get("credit"),
            # Absent on every snapshot frozen before provenance existed,
            # which is the right answer for them: nothing was recorded, so
            # nothing is claimed.
            "provenance": provenance.public_shape(s.get("provenance")),
            "html": html,
        })
    lowdown = next((s for s in snap["sections"] if s["module_key"] == "lowdown"), None)
    excerpt = headline = hook = None
    if lowdown:
        parts = lowdown["content_md"].split("\n\n")
        # The Lowdown's own headline is the first heading that is not just the
        # module's name again ("# The Lowdown" / "## Vol 8.I: Back On
        # Station"). It is the single best thing to put at the top of the
        # front page, so lift it out rather than making a reader click
        # through to find out what the issue is about.
        for p in parts:
            p = p.strip()
            if p.startswith("#"):
                text = p.lstrip("#").strip()
                if text.lower() != (snap.get("issue_label") or "").lower() \
                        and text.lower() != lowdown["title"].lower():
                    headline = text
                    break
        paras = [p for p in parts if p.strip() and not p.strip().startswith("#")]
        excerpt = _render_md(_lede(paras)) if paras else None
        hook = _hook_of(paras[0]) if paras else None
    return {
        "issue_key": snap["issue_key"], "issue_label": snap["issue_label"],
        "season": snap["season"], "published_at": snap.get("published_at"),
        "preview": preview, "sections": sections,
        "section_titles": [{"anchor": s["anchor"], "title": s["title"]} for s in sections],
        "lowdown_excerpt_html": excerpt,
        "headline": headline,
        "hook": hook,
        "href": snap["href"],
        "revisions": snap.get("revisions") or [],
        "revised_at": (snap.get("revised_at") or "")[:10] or None,
        "revision_note": snap.get("revision_note"),
        # Only on the issue for the week that is on the board now.
        "live": live,
    }


MAX_SCAN_WEEK = 18  # scan the whole stored season regardless of current_week


def _standings_rows(storage: Storage, league: League, names: dict[int, dict],
                    week: int, slugs: dict[int, str] | None = None) -> tuple[list[dict], int]:
    rosters = storage.get_rosters(league.league_id)
    scores = weekly_scores(storage, league.league_id, MAX_SCAN_WEEK)
    ap = all_play(scores)
    weeks_played = len({wk for rows in scores.values() for wk, _ in rows})
    analysis = analyze_week(storage, league, week) if weeks_played else None
    a_teams = {t["roster_id"]: t for t in (analysis or {}).get("teams", {}).values()} if analysis else {}
    # Records and points from the games that have finished, so the table
    # agrees with its own caption. Sleeper's own counters advance on a
    # different schedule; see derived_records.
    derived = derived_records(storage, league.league_id, MAX_SCAN_WEEK)

    def _rec(r: dict) -> dict:
        return derived[r["roster_id"]]

    fpts_rank = {r["roster_id"]: i + 1 for i, r in enumerate(
        sorted(rosters, key=lambda r: -_rec(r)["fpts"]))}
    slots = lineup_slots(storage.get_league(league.league_id) or {})
    season_eff = (season_efficiency(storage, slots, league.league_id, MAX_SCAN_WEEK)
                  if weeks_played else {})
    rows_out = []
    for r in sorted(rosters, key=lambda r: (-_rec(r)["wins"], -_rec(r)["fpts"])):
        rid = r["roster_id"]
        rec = _rec(r)
        apd = ap.get(rid)
        at = a_teams.get(rid, {})
        eff = season_eff.get(rid)
        rows_out.append({
            "roster_id": rid,
            "name": names[rid]["name"] or f"Roster {rid}",
            "slug": (slugs or {}).get(rid),
            "wins": rec["wins"], "losses": rec["losses"],
            "pf": rec["fpts"], "pa": rec.get("pa", 0.0),
            "streak": at.get("streak"),
            "all_play": f"{apd['wins']}-{apd['losses']}" if apd else None,
            "points_rank": fpts_rank[rid],
            "efficiency": f"{eff['pct']:.0f}%" if eff else None,
            "efficiency_pct": eff["pct"] if eff else None,
            "left_on_bench": eff["left_on_bench"] if eff else None,
        })
    return rows_out, weeks_played


def _team_slugs(storage: Storage, league: League, names: dict[int, dict]) -> dict[int, str]:
    """The team-page slugs. One definition, in team_names, shared with the
    publish freeze so a snapshot's `teams[].slug` is the slug the site uses."""
    from leaguepage.team_names import public_slugs

    return public_slugs(storage, league, names)


def _comments_ctx(league: League, season: str, issue_key: str) -> dict | None:
    """giscus config for a published native issue page, or None. All values
    are public client-side config by design; imported historical archive
    pages never call this, so they stay read-only."""
    from leaguepage.config import COMMENTS

    c = COMMENTS
    if not (c.get("repo") and c.get("repo_id") and c.get("category_id")):
        return None
    term = f"{league.slug}:{season}:{issue_key}"
    if term in (c.get("disabled_issues") or []):
        return None
    return {"repo": c["repo"], "repo_id": c["repo_id"], "category": c.get("category", ""),
            "category_id": c["category_id"], "term": term,
            "theme": "dark" if league.theme == "disco" else "light"}


def _coalition_card(coalitions: dict, league: League, rid: int) -> dict | None:
    for c in coalitions.get("coalitions", []):
        m = c.get("roster_mapping") or {}
        if m.get("status") == "confirmed" and m.get("league") == league.slug and m.get("roster_id") == rid:
            idents = [coalitions["identities"][k] for k in c.get("members", [])
                      if coalitions.get("identities", {}).get(k, {}).get("status") == "confirmed"]
            flags = "".join(FLAGS.get((i.get("nationality") or "").split(" / ")[-1], "")
                            for i in idents)
            roles = " · ".join(i.get("role", "") for i in idents if i.get("role"))
            return {"label": f"{c['name']} coalition", "flags": flags, "roles": roles}
    return None


def newest_standing_move(rows: list[dict], rid: int, since_week: int | None,
                         held: set[str]) -> dict | None:
    """The newest move filed in the latest finished week or after it, while
    it still holds: the players it added are still on the roster and the
    ones it dropped have not come back. `rows` are newest first. A card's
    "Changed" row read a week-one claim as this week's news."""
    if since_week is None:
        return None
    for m in rows:
        if m["week"] < since_week:
            return None
        adds = {a["pid"] for a in m.get("adds") or [] if a.get("rid") == rid}
        drops = {d["pid"] for d in m.get("drops") or [] if d.get("rid") == rid}
        if adds <= held and not (drops & held):
            return m
    return None


def _published_module_sections(snaps: list[dict], module_key: str) -> list[dict]:
    out = []
    for snap in snaps:
        for s in snap["sections"]:
            if s["module_key"] == module_key:
                out.append({"issue_label": f"{snap['season']} {snap['issue_label']}",
                            "html": _render_md(s["content_md"])})
    return out


def build_league(
    storage: Storage,
    league: League,
    env: Environment,
    out_dir: Path,
    pages: list[str],
    warnings: list[str],
    *,
    published_dir: Path,
    editorial_dir: Path | None,
    preview_issue: str | None = None,
) -> None:
    league_data = storage.get_league(league.league_id) or {}
    season = str(league_data.get("season") or "")
    week = int(storage.get_meta("current_week") or 1)
    # Sunday afternoon, half the league has played and the rest have not.
    # Every number below has to know that, or the site calls a 39.82 to
    # 0.00 fragment a final score and the standings crown a leader on it.
    states = week_states(storage, league.league_id, MAX_SCAN_WEEK)
    live_week = next((wk for wk in sorted(states) if states[wk] == IN_PROGRESS), None)
    week_is_final = states.get(week) == COMPLETE
    names = resolve_public_names(storage, league)
    for rid, v in names.items():
        if v["name"] is None:
            warnings.append(f"{league.slug}: roster {rid} has no confirmed public "
                            "display name; shown as 'Roster N' on data pages and "
                            "blocking any issue publication.")
    slugs = _team_slugs(storage, league, names)
    coalitions = load_coalitions()
    snaps = _load_snapshots(league, published_dir, warnings)

    # Nine nav destinations and none of them was the issue: the thing
    # this whole product exists to publish was reachable only from the
    # home page and a link list at the bottom of it.
    issue_nav = ({"href": snaps[0]["href"],
                  "label": snaps[0].get("issue_label") or "This issue"}
                 if snaps else None)

    og = OG_IMAGES.get(league.slug)

    public_by_rid = {rid: (names[rid]["name"] or f"Roster {rid}") for rid in slugs}

    def render(rel: str, template: str, depth: int, *,
               description: str = "", **ctx) -> None:
        # lroot is the prefix from this page back to the LEAGUE root. Derive it
        # from the output path itself; the historical depth argument counted
        # from the site root and left every relative link one level too high.
        lroot = "../" * rel.count("/")
        # Where the stylesheet, logos and scripts live, relative to this
        # page. A variable rather than five inline joins, so the Desk can
        # serve the same documents with its own asset route.
        asset_root = f"{lroot}../assets/" if league else f"{lroot}assets/"
        # Every page gets the name-to-team-page map, built against its own
        # relative root. A name we cannot resolve renders as text.
        team_links = {nm: f"{lroot}team/{slugs[rid]}/index.html"
                      for rid, nm in public_by_rid.items()}
        html = env.get_template(template).render(
            league=league, season=season, lroot=lroot, team_links=team_links,
            issue_nav=issue_nav,
            css_name=league.slug, asset_root=asset_root,
            # Every page carries the league's team slugs so the My Team nav
            # shortcut can tell a live choice from a stale one. It used to
            # look for a card with that slug, and the cards only exist on
            # the home page, so the shortcut was hidden on the other 96.
            team_slugs=" ".join(sorted(slugs[rid] for rid in public_by_rid)),
            page_description=description,
            canonical=f"{SITE_URL}/{league.slug}/{rel}",
            og_image=f"{SITE_URL}/assets/{og[0]}" if og else None,
            og_image_width=og[1] if og else None,
            og_image_height=og[2] if og else None,
            **ctx)
        _write(out_dir, f"{league.slug}/{rel}", html, pages)

    # matchups (Common Tactical Picture): one view of the week's games,
    # read by the board on the front page, the matchups page and every team
    # page. What he wrote is what the published issue says he wrote, keyed
    # on the two roster ids, which do not move; matchup_state is Desk
    # intent and never decides what a reader sees. The snapshot is the one
    # `snaps` already holds -- the latest revision -- read once.
    computed = compute_week(storage, league, week)
    week_snap = next((s for s in snaps if s.get("issue_key") == f"week-{week:02d}"), None)
    previews, unmapped = _published_previews(week_snap, week)
    for h in unmapped:
        warnings.append(
            f"{league.slug}: published week {week} preview '{h[:60]}' could not "
            f"be matched to a game; that card falls back to Scout View")
    views = build_matchup_views(computed, week, names=names, slugs=slugs,
                                previews=previews, final=week_is_final)
    cards = [v.as_card(render_md=_render_md) for v in views]

    # Which sections of an issue name which team: the index a reader who
    # arrived from the group chat actually wants. Read with the names the
    # issue froze, so a rename never re-attributes an old sentence, and
    # against the rostered players' names, so a team called by a first
    # name is not found in a player's.
    from leaguepage.pubqa import _norm_tokens
    from leaguepage.receipts import _distinctive_tokens

    player_names: set[str] = set()
    for r_ in storage.get_rosters(league.league_id):
        for pid in (r_.get("players") or []):
            nm_ = (storage.get_player(pid) or {}).get("full_name")
            if nm_:
                player_names.add(nm_)

    players_by_word = named_in.player_index(player_names)

    def _named_index(snap: dict, ctx: dict) -> list[dict]:
        """Per team, the sections of this issue that name it, as links the
        page can land: a section the page renders, or a game id it placed.
        A game heading the page could not place sends the reader to the
        preview section instead. A section naming every team says nothing
        about any one of them and is left out; the reader's own game comes
        first, then the sections that name the fewest teams."""
        then = matchup_identity.snapshot_names(snap)
        if not then:
            return []
        rendered = {sec["anchor"] for sec in ctx["sections"]}
        placed = set().union(*(named_in.placed_ids(sec["html"]) for sec in ctx["sections"]))
        distinct = _distinctive_tokens({rid: _norm_tokens(nm) for rid, nm in then.items()})
        per_rid: dict[int, list[dict]] = {}
        for rid, nm in then.items():
            if rid not in slugs:
                continue
            secs = []
            for sec in named_in.sections_naming(
                    snap, rid, name=nm,
                    distinctive={t for t, r_ in distinct.items() if r_ == rid},
                    player_names=players_by_word):
                if sec.get("game"):
                    if sec["anchor"] not in placed:
                        if sec["section"] not in rendered:
                            continue
                        sec = dict(sec, anchor=sec["section"])
                elif sec["anchor"] not in rendered:
                    continue
                secs.append(sec)
            per_rid[rid] = secs
        reach: dict[str, int] = {}
        for secs in per_rid.values():
            for sec in secs:
                if not sec.get("game"):
                    reach[sec["anchor"]] = reach.get(sec["anchor"], 0) + 1
        everyone = len(then)
        out = []
        for rid, secs in per_rid.items():
            keep = [sec for sec in secs
                    if sec.get("game") or reach.get(sec["anchor"], 0) < everyone]
            keep.sort(key=lambda sec: (not sec.get("game"), reach.get(sec["anchor"], 0)))
            if keep:
                out.append({"slug": slugs[rid], "name": public_by_rid.get(rid, then[rid]),
                            "sections": [{"title": sec["title"], "anchor": sec["anchor"]}
                                         for sec in keep]})
        return out

    # issue permalinks from frozen snapshots
    latest_ctx = None
    named_newest: dict[str, dict] = {}
    # `snaps` is newest first, so the neighbour before an issue in the list
    # is the newer one. The imported archive pages have carried prev/next
    # since they were built; the issues published this season never had it,
    # so the old ones browsed better than the new ones.
    for i, snap in enumerate(snaps):
        ctx = _issue_ctx(snap, live=(_live_strip(cards, week, week_is_final)
                                     if snap.get("issue_key") == f"week-{week:02d}"
                                     else None))
        named = _named_index(snap, ctx)
        if latest_ctx is None:
            latest_ctx = ctx
            named_newest = {n["slug"]: dict(n, href=snap["href"],
                                            label=snap.get("issue_label") or "this issue")
                            for n in named}

        def _neighbour(j: int) -> dict | None:
            if not 0 <= j < len(snaps):
                return None
            n = snaps[j]
            return {"href": n["href"], "label": n.get("issue_label") or n["issue_key"]}

        render(f"{snap['season']}/{snap['issue_key']}/index.html", "public/issue_page.html",
               2, description=_issue_description(ctx, league), og_type="article",
               issue=ctx, current_nav="Archive", named=named,
               newer=_neighbour(i - 1), older=_neighbour(i + 1),
               comments=_comments_ctx(league, snap["season"], snap["issue_key"]))

    # optional commissioner preview of an unpublished issue (dist-preview only)
    if preview_issue:
        snap = preview_snapshot(storage, league, season, preview_issue,
                                base_dir=editorial_dir)
        ctx = _issue_ctx(snap, preview=True)
        if latest_ctx is None:
            latest_ctx = ctx
        render(f"{season}/{preview_issue}/index.html", "public/issue_page.html",
               2, description=_issue_description(ctx, league), og_type="article",
               issue=ctx, current_nav=None)
        warnings += [f"{league.slug}: preview build includes UNPUBLISHED issue "
                     f"'{preview_issue}' — never deploy this output."]

    # The Common Tactical Picture page renders further down, once the
    # positional profile, transactions and draft recaps exist: a matchup with
    # no approved preview gets a computed Scout View instead of the words
    # "Preview pending", and Scout View needs all three.

    # standings (+ restrained analysis: movers, form, playoff picture)
    standings, weeks_played = _standings_rows(storage, league, names, week, slugs)
    from leaguepage.team_analytics import (
        playoff_outlook as _po, recent_form as _rf,
        scoring_streaks as _ss, snapshot_deltas as _sd,
    )

    st_analysis = {"movers": [], "hot": [], "trouble": [], "playoff": None}
    _deltas = _sd(storage, league, season, weeks_played)
    for rid, notes in _deltas.items():
        for n_ in notes:
            if n_.startswith("standings"):
                st_analysis["movers"].append(
                    f"{names[rid]['name'] or f'Roster {rid}'}: {n_}")
    _form = _rf(storage, league, week)
    _streaks = _ss(storage, league, week)
    if _form:
        n_teams = len(_form)
        for rid, f_ in _form.items():
            nm_ = names[rid]["name"] or f"Roster {rid}"
            if f_["rank"] <= 2 or (_streaks.get(rid, {}).get("kind") == "top-half scoring"):
                st_analysis["hot"].append(f"{nm_}: #{f_['rank']} scoring over the last {f_['window_label']}")
            if f_["rank"] >= n_teams - 1 or (_streaks.get(rid, {}).get("kind") == "bottom-half scoring"):
                st_analysis["trouble"].append(f"{nm_}: #{f_['rank']} of {n_teams} over the last {f_['window_label']}")
    _outlook = _po(storage, league, week)
    if _outlook.get("stage") == "too_early":
        st_analysis["playoff"] = {"note": _outlook["note"],
                                  "spots": _outlook["playoff_teams"]}
    elif "teams" in _outlook:
        rows_ = sorted(_outlook["teams"].items(), key=lambda kv: -kv[1]["odds"])
        st_analysis["playoff"] = {
            "spots": _outlook["playoff_teams"], "stage": _outlook["stage"],
            "rows": [{"name": names[rid]["name"] or f"Roster {rid}",
                      "band": t_["band"],
                      "odds": (f"{t_['odds']:.0%}" if _outlook["stage"] == "percentages"
                               else None)}
                     for rid, t_ in rows_],
            "note": _outlook.get("note")}
    # The table already carried all-play. The gap between a record and the
    # record its scoring earned is the number the league argues about, and
    # nobody computes it in their head from two columns.
    from leaguepage.reality_check import reality_check

    _pub = {rid: v["name"] or f"Roster {rid}" for rid, v in names.items()}
    reality = reality_check(storage, league, week, _pub, slugs)
    render("standings/index.html", "public/standings.html", 2,
           description=(f"Records, points for and against, all-play and lineup "
                        f"efficiency for every {league.display_name} team, "
                        f"{_through(weeks_played)}."),
           standings=standings, weeks_played=weeks_played, reality=reality,
           analysis=st_analysis, current_nav="Standings")

    # power (commissioner ranking; published-safe only)
    ranking_ctx, label, ranking_movers = [], None, None
    board_key = None
    from leaguepage.issue_builder import previous_ranking_label
    from leaguepage.change_inbox import ordinal as _ordinal

    def _published_board(candidate_label: str) -> list[dict]:
        """The rows under a label, only when the issue that carried them
        has shipped. A board he is still editing is not a public ranking,
        and neither is the direction it would move the arrows."""
        rows = storage.get_power_rankings(league.slug, season, candidate_label)
        if not rows or any(any(bm in (r.get("note") or "") for bm in BLOCKED_MARKERS)
                           for r in rows):
            return []
        issue_key = "draft" if candidate_label == "preseason" else candidate_label
        return rows if publish.is_published(league.slug, season, issue_key,
                                            published_dir=published_dir) else []

    # The newest PUBLISHED board, walking back from the current week. This
    # used to try the current week and "preseason" only, so from the first
    # day of week 3 it skipped the week-2 ranking he had published, fell
    # through to the prose of the Draft Issue, and every movement tag went
    # blank because "preseason" is a label nothing has ever written.
    for candidate_label in ([f"week-{w:02d}" for w in range(week, 0, -1)] + ["preseason"]):
        rows = _published_board(candidate_label)
        if not rows:
            continue
        label = "Draft Issue" if candidate_label == "preseason" else issue_label(candidate_label)
        board_key = "draft" if candidate_label == "preseason" else candidate_label
        tiers = {1: "Peer Competition", 2: "Near-Peer Competition",
                 3: "Competitive but Flawed", 4: "Strategic Reassessment Required"}
        # Week 5 is measured against week 4, not against August, and only
        # against a board that was itself published. The Draft Issue's
        # ranking is in draft-value units and is never a "previous rank".
        prev_label = previous_ranking_label(candidate_label)
        if prev_label == "preseason":
            # The Desk offers week 1 against August; the public page does
            # not, because the Draft Issue's board is in draft-value units.
            prev_label = None
        prev = {p["roster_id"]: p for p in (_published_board(prev_label) if prev_label else [])}
        climbs: list[tuple[int, int, int, str]] = []
        for r in rows:
            rid = r["roster_id"]
            p = prev.get(rid)
            movement = None
            nm_ = names[rid]["name"] or f"Roster {rid}"
            if p and p.get("rank") and r.get("rank"):
                diff = p["rank"] - r["rank"]
                movement = (f"up {diff}" if diff > 0 else f"down {-diff}" if diff < 0 else None)
                climbs.append((diff, p["rank"], r["rank"], nm_))
            rec = next((s for s in standings if s["roster_id"] == rid), {})
            ranking_ctx.append({
                "rank": r["rank"], "name": nm_,
                "movement": movement, "tier_name": tiers.get(r.get("tier")),
                "record": f"{rec.get('wins', 0)}-{rec.get('losses', 0)} · {rec.get('pf', 0)} PF",
                "note": r.get("note"),
                "roster_id": rid,
            })
        if climbs and prev_label:
            # Two facts, not a leaderboard: the one who climbed most and
            # the one who fell most, as places, since the previous board.
            up = max(climbs, key=lambda c: c[0])
            down = min(climbs, key=lambda c: c[0])
            ranking_movers = {
                "since": issue_label(prev_label),
                "climb": (f"{up[3]}, {_ordinal(up[1])} to {_ordinal(up[2])}"
                          if up[0] > 0 else None),
                "fall": (f"{down[3]}, {_ordinal(down[1])} to {_ordinal(down[2])}"
                         if down[0] < 0 else None),
            }
        break
    ranking_source = None
    _unidentified: set[int] = set()

    def _reading_names(snap: dict) -> dict[int, str]:
        """The names an issue's prose is read with: its own frozen ones, and
        nothing else. An issue that carries none is reported once, with
        the remedy, and its prose attributes to nobody."""
        then = matchup_identity.snapshot_names(snap)
        if not then and id(snap) not in _unidentified:
            _unidentified.add(id(snap))
            warnings.append(
                f"{league.slug}: {snap['issue_label']} carries no team identity, so "
                "its prose is read as naming nobody; run "
                "scripts/backfill_legacy_identity.py --write")
        return then

    def _ranking_in(snap: dict) -> dict | None:
        from leaguepage.published_ranking import extract_ranking

        pub_names = {rid: names[rid]["name"] or f"Roster {rid}" for rid in names}
        # The names this issue knew, not today's: a rename after it
        # shipped must not re-attribute its rows.
        then = _reading_names(snap)
        toks = {rid: {t.strip("()'\u2019.,").lower() for t in nm.split()}
                for rid, nm in then.items()}
        return extract_ranking(snap["sections"], league_slug=league.slug,
                               season=snap["season"], issue_key=snap["issue_key"],
                               name_tokens=toks, public_names=pub_names)

    def _source_of(snap: dict, found: dict) -> dict:
        return {"label": snap["issue_label"],
                "section": found["section_title"],
                "corrected": found.get("corrected"),
                "href": f"{snap['href']}#{found['anchor']}"
                if found["anchor"] else snap["href"]}

    if ranking_ctx and board_key:
        # A board kept in the table still has its argument in the issue
        # that published it. The page showed the order with blank notes and
        # no way to the section he wrote, so the capsules come from his
        # published prose wherever the table has none, and the source line
        # points at that section.
        snap = next((sn for sn in snaps if sn["issue_key"] == board_key
                     and sn["season"] == season), None)
        found = _ranking_in(snap) if snap else None
        if found:
            ranking_source = _source_of(snap, found)
            words = {row["roster_id"]: row.get("note") for row in found["rows"]}
            for r_ in ranking_ctx:
                if not r_.get("note") and words.get(r_["roster_id"]):
                    r_["note"] = words[r_["roster_id"]]
        elif snap:
            # The reader parses ranked headings; his week-2 boards are bold
            # lines and a numbered list, so no capsules come back. The link
            # to the section he published still does.
            sec = next((x for x in snap["sections"] if x["module_key"] == "power"), None)
            if sec:
                ranking_source = {"label": snap["issue_label"], "section": sec["title"],
                                  "corrected": False, "href": f"{snap['href']}#power"}

    if not ranking_ctx:
        # He publishes the ranking as prose in the Draft Issue and nothing
        # ever put it in the power_rankings table, so the page showed the
        # model board alone and the most interesting argument on the site
        # sat two clicks away with nothing pointing at it. Read the order he
        # published.
        for snap in snaps:
            found = _ranking_in(snap)
            if not found:
                continue
            label = snap["issue_label"]
            ranking_source = _source_of(snap, found)
            for row in found["rows"]:
                rid = row["roster_id"]
                rec = next((s_ for s_ in standings if s_["roster_id"] == rid), {})
                ranking_ctx.append({
                    "rank": row["rank"], "name": row["name"], "movement": None,
                    "tier_name": None,
                    # preseason, "0-0 . 0.0 PF" on every row is just noise
                    "record": (f"{rec.get('wins', 0)}-{rec.get('losses', 0)} "
                               f"\u00b7 {rec.get('pf', 0)} PF"
                               if weeks_played else None),
                    # What he actually wrote about them. The page had a slot
                    # for this and was passing None into it.
                    "note": row.get("note") or None, "roster_id": rid,
                })
            break
    # Peer and Near-Peer renders below, once the positional profile exists:
    # with no published Commissioner ranking the page shows the Model Board
    # rather than "No ranking has been published yet this season."

    # teams index + team pages
    published_awards = []
    for snap in snaps:
        d = storage.get_award_decisions(league.slug, snap["season"], snap["issue_key"])
        for key, dec in d.items():
            if dec["decision"] in ("awarded", "manual"):
                published_awards.append({"award_key": key, "winner": dec.get("winner"),
                                         "winner_roster_id": dec.get("winner_roster_id"),
                                         "issue": f"{snap['season']} {snap['issue_label']}"})
    # An award decided before decisions fixed the roster matches by text
    # against today's slug or name. One that matches neither -- a slug from
    # a name since changed -- sits on no team page, and the build says so
    # rather than dropping it in silence.
    for a in published_awards:
        if a.get("winner_roster_id") is not None or not a.get("winner"):
            continue
        # Slug-shaped text only: a player or free text names no team on
        # purpose (Most Likely to Age Badly went to a player).
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", a["winner"]):
            continue
        if not any(a["winner"] in (slugs.get(r), names[r].get("name") or f"Roster {r}")
                   for r in names):
            warnings.append(
                f"{league.slug}: award {AWARD_NAMES.get(a['award_key'], a['award_key'])} "
                f"({a['issue']}) names '{a['winner']}', which is no team's current name "
                "or slug, so it is on no team page; re-decide it on the awards page "
                "to fix the roster")

    scores = weekly_scores(storage, league.league_id, MAX_SCAN_WEEK)
    ap = all_play(scores)

    # deterministic team analytics: positional strength, form, outlook
    from leaguepage.team_analytics import (
        label_for_rank, playoff_outlook, positional_profile,
        recent_form, scoring_streaks, snapshot_deltas, strengths_weaknesses,
        team_outlook,
    )

    weeks_played_league = max((len(v) for v in scores.values()), default=0)
    profile = positional_profile(storage, league, weeks_played=weeks_played_league)
    outlook = playoff_outlook(storage, league, week)
    form = recent_form(storage, league, week)
    streak_map = scoring_streaks(storage, league, week)
    deltas = snapshot_deltas(storage, league, season, weeks_played_league)

    # transaction rationale: Force Flow reading + team Key Moves. The
    # internal confidence field never reaches a template context.
    from leaguepage.transaction_analysis import analyze_transactions

    tx_rows = analyze_transactions(storage, league, MAX_SCAN_WEEK)
    tx_by_rid: dict[int, list[dict]] = {}
    for _row in tx_rows:
        if _row.get("significant"):
            for _rid in _row["rids"]:
                tx_by_rid.setdefault(_rid, []).append(_row)

    held = {r_["roster_id"]: set(r_.get("players") or [])
            for r_ in storage.get_rosters(league.league_id)}

    def fresh_move(rid: int, since_week: int | None) -> dict | None:
        row = newest_standing_move(tx_by_rid.get(rid, []), rid, since_week,
                                   held.get(rid, set()))
        return _move_ctx(row) if row else None

    def _move_ctx(row: dict) -> dict:
        # One shape for every surface that shows a move, with the team(s)
        # carried structurally so the page can put them first and link them.
        return move_unit(row, public_by_rid)

    from leaguepage.draft_aging import (aging_line, departed_headliners,
                                        draft_aging)
    from leaguepage.draft_aging import team_summary as aging_summary

    aging_by_rid = draft_aging(storage, league)

    # draft market value: shared by the draft page and team Draft Recaps
    from leaguepage.adp import load_adp_for_league
    from leaguepage.draft_analysis import analyze_league_draft
    from leaguepage.draft_value import (
        classify_pick, headline_deviations, position_order_context,
    )

    _adp = load_adp_for_league(league)
    draft_analysis = analyze_league_draft(storage, league, managers={}, adp=_adp)
    league_size = (draft_analysis or {}).get("total_teams") or profile["n"]
    analysis_picks = (draft_analysis or {}).get("picks") or []
    recap_by_rid: dict[int, dict] = {}
    if draft_analysis:
        for t in draft_analysis["teams"]:
            _picks = [dict(p, dv=classify_pick(p.get("delta"), league_size,
                                             off_board=p.get("off_board", False)))
                      for p in t["picks_by_round"]]
            # Headline Reach/Steal are skill positions only, matching the
            # Draft page: overall ECR ranks every K and DST below the
            # draftable range while lineups force everyone to draft one, so
            # a kicker's 80-pick "reach" measures the reference board's
            # shape, not a roster decision. It was headlining team pages as
            # the Biggest Reach, which is the calibration decision leaking.
            _hd = headline_deviations(t["picks_by_round"], league_size, top=1)
            _st = [dict(p, dv=classify_pick(p["delta"], league_size,
                                        off_board=p.get("off_board", False)),
                        context=position_order_context(_adp, analysis_picks, p))
                   for p in _hd["special_teams"][:2]]
            _aged = aging_by_rid.get(t["roster_id"]) or []
            _labels = {}
            for _h, _lab in ((_hd["skill_reaches"], "REACH"),
                             (_hd["skill_steals"], "STEAL")):
                for _p in _h[:1]:
                    _labels[_p["name"]] = _lab
            recap_by_rid[t["roster_id"]] = {
                # The draft page anchors each team on the draft analysis's
                # own slug, which is not the site's team-page slug. Two
                # different slugs, on purpose and already documented where
                # the draft page builds them; carrying the right one here is
                # what keeps the team page's link off a 404.
                "draft_slug": t["team_slug"],
                "aging": aging_summary(_aged) if _aged else None,
                # Never a re-grade: REACH and STEAL are the market call made
                # on the night and stay exactly as they were. This says only
                # whether the player is still here.
                "departed": [dict(r, line=aging_line(r))
                             for r in departed_headliners(_aged, _labels)],
                "picks": _picks,
                "biggest_reach": (dict(_hd["skill_reaches"][0],
                                       dv=classify_pick(_hd["skill_reaches"][0]["delta"],
                                                        league_size))
                                  if _hd["skill_reaches"] else None),
                "biggest_steal": (dict(_hd["skill_steals"][0],
                                       dv=classify_pick(_hd["skill_steals"][0]["delta"],
                                                        league_size))
                                  if _hd["skill_steals"] else None),
                "special_teams": _st,
            }

    # Common Tactical Picture: a Commissioner preview when one is approved,
    # a computed Scout View when there is not, and nothing at all when the
    # matchup genuinely has nothing to say for itself.
    from leaguepage.history import matchup_history
    from leaguepage.model_views import scout_view
    from leaguepage.receipts import receipts_for_matchup

    from leaguepage.leverage import describe_stake, week_leverage
    from leaguepage.team_analytics import format_odds

    # What this week's games are actually worth. Returns None until the
    # table means something and the schedule is known, and says nothing
    # about a team whose result barely moves its own odds.
    leverage = week_leverage(storage, league, week) or {}
    leverage_teams = leverage.get("teams") or {}

    moves_ctx_by_rid = {rid: [_move_ctx(r) for r in rows]
                        for rid, rows in tx_by_rid.items()}
    public_names = {rid: v["name"] or f"Roster {rid}" for rid, v in names.items()}
    if computed:
        # Alias-aware, so history.py can drop an archive quote carrying a
        # private alias and pick the next candidate instead of poisoning the
        # build audit two stages later.
        handles = _private_handles(sorted(public_names.values()))
        by_key = {v.key: v for v in views}
        for card in cards:
            view = by_key.get(card["key"])
            sm = view.scored if view else None
            card["scout"] = (
                None if card["preview_html"] or not sm else
                scout_view(sm["matchup"], profile=profile, names=public_names,
                           tags=card["tags"], moves_by_rid=moves_ctx_by_rid,
                           recap_by_rid=recap_by_rid))
            # History runs regardless of whether a preview exists: the
            # Commissioner's prose and the receipts are complementary.
            card["history"] = matchup_history(
                storage, league, season, week, sm["matchup"],
                sm.get("story_memory") or {}, public_names,
                private_handles=handles) if sm else []
            # One tracked take involving either side, at most. A matchup card
            # carrying three old quotes is a scrapbook, not a callback.
            stakes = []
            for t in (sm["matchup"]["teams"] if sm else []):
                lv = leverage_teams.get(t["roster_id"])
                if not lv or not lv["material"]:
                    continue
                stakes.append({
                    "name": public_names.get(t["roster_id"], ""),
                    "slug": slugs.get(t["roster_id"]),
                    "line": (f"{format_odds(lv['if_win'])} to make the playoffs "
                             f"with a win, {format_odds(lv['if_lose'])} with a loss"),
                    "verdict": describe_stake(lv["if_win"], lv["if_lose"]),
                })
            card["stakes"] = stakes
            card["past_statement"] = receipts_for_matchup(
                storage, league, season, week, names,
                [t["roster_id"] for t in sm["matchup"]["teams"]]) if sm else None
    render("matchups/index.html", "public/matchups.html", 2,
           description=(f"Week {week} in {league.display_name}: {len(cards)} "
                        f"matchup{'' if len(cards) == 1 else 's'}, what each one "
                        f"turns on and what is at stake."),
           cards=cards, week=week, current_nav="Common Tactical Picture")

    # Peer and Near-Peer: the Commissioner's ranking is authoritative when it
    # exists; the Model Board fills the page when it does not, and stays on
    # as a comparison column when it does, because the disagreement is the
    # entertaining part.
    from leaguepage.model_views import compare_to_commissioner, model_board

    _adp_src = load_adp_for_league(league)
    board = model_board(source=(_adp_src.provenance_label() if _adp_src else None),
                        profile=profile,
                        names={rid: v["name"] or f"Roster {rid}"
                               for rid, v in names.items()},
                        slugs=slugs, standings=standings, form=form,
                        weeks_played=weeks_played_league)
    disagreements_ctx, disagree_floor = [], 0
    if ranking_ctx:
        ranking_ctx = compare_to_commissioner(board, ranking_ctx)
        for row in ranking_ctx:
            row["slug"] = slugs.get(row.get("roster_id"))
        from leaguepage.published_ranking import disagreements

        disagreements_ctx, disagree_floor = disagreements(ranking_ctx)
    render("power/index.html", "public/power.html", 2,
           description=(f"Where every {league.display_name} team ranks, "
                        f"{_through(weeks_played_league)} \u2014 and where the "
                        f"Commissioner and the model disagree."),
           rankings=ranking_ctx, label=label, board=board, movers=ranking_movers,
           board_provenance=(provenance.describe_machine("model-board")
                             if board and board.get("rows") else None),
           ranking_source=ranking_source, disagreements=disagreements_ctx,
           disagree_floor=disagree_floor,
           current_nav="Peer and Near-Peer")

    # Team pages: a personal briefing on top, editorial weighting under it,
    # and a section order that ages the draft down the page as results
    # accumulate.
    from leaguepage.front_page import season_state
    from leaguepage.pubqa import _norm_tokens
    from leaguepage.team_briefing import (
        build as build_briefing, editorial_strengths, league_mentions,
        section_order,
    )

    front_state = season_state(
        weeks_played_league, week,
        (league_data.get("settings") or {}).get("playoff_week_start"))
    name_tokens = {rid: _norm_tokens(v["name"]) for rid, v in names.items()
                   if v["name"]}

    def _tokens_for(snap: dict) -> dict[int, set[str]]:
        """The tokens a historical issue's prose is read with: its own
        frozen names, or the admissible subset of today's. Never today's
        table as a whole: a roster with no name for that issue has no
        mentions in it."""
        return {rid: _norm_tokens(nm) for rid, nm in _reading_names(snap).items()}
    # Tracked takes first, archive-derived receipts after; receipts_for_team
    # applies that order and caps the list.
    from leaguepage.receipts import receipts_for_team

    # What happened in the game that just finished. One of twenty-two team
    # pages named a result before this: the page answered "how am I doing"
    # three times and "what happened" never, which is the question a manager
    # arrives with. Gated on a COMPLETE week, so a half-played Sunday is
    # never presented as one.
    last_week_by_rid = last_week.build(
        storage, league, week,
        {rid: (v["name"] or f"Roster {rid}") for rid, v in names.items()},
        slugs, slots=lineup_slots(storage.get_league(league.league_id) or {}))

    team_receipts_by_rid = {
        rid: receipts_for_team(storage, league, season, week, snaps, names, rid)
        for rid in names}

    # One compact card per team for the "Your week" module. The build cannot
    # know whose browser this is, so every card ships and the client reveals
    # one; the alternative is an account, and this product does not want one.
    myteam_cards: list[dict] = []
    team_cards = []
    card_by_key = {c["key"]: c for c in cards}
    # His ranking moving is the one "what changed" a reader cannot get
    # from Sleeper. Same rows the power page prints, so the two agree.
    rank_move_by_rid = {r_["roster_id"]: {"movement": r_["movement"], "rank": r_["rank"],
                                          "since": (ranking_movers or {}).get("since")}
                        for r_ in ranking_ctx if r_.get("movement") and ranking_movers}
    # The same derived record the standings table uses, so a team page
    # cannot say 2-0 while the table it links to says 1-0.
    _by_rid = {s["roster_id"]: s for s in standings}
    for r in storage.get_rosters(league.league_id):
        rid = r["roster_id"]
        _row = _by_rid[rid]
        rec = {"wins": _row["wins"], "losses": _row["losses"],
               "ties": 0, "fpts": _row["pf"]}
        nm = names[rid]["name"] or f"Roster {rid}"
        st = next((i + 1 for i, s in enumerate(standings) if s["roster_id"] == rid), None)
        team_cards.append({"slug": slugs[rid], "name": nm,
                           "record": f"{rec['wins']}-{rec['losses']}", "standing": st,
                           "model_rank": next((row["rank"] for row in board["rows"]
                                               if row["roster_id"] == rid), None),
                           "coalition": _coalition_card(coalitions, league, rid),
                           "pos_ranks": {pos: profile["ranks"][pos][rid]
                                         for pos in profile["positions"]}})
        roster_players = []
        for pid in (r.get("players") or []):
            p = storage.get_player(pid) or {}
            roster_players.append({"name": p.get("full_name") or pid,
                                   "position": p.get("position") or "?",
                                   "nfl": p.get("team") or "FA"})
        roster_players.sort(key=lambda p: ({"QB": 0, "RB": 1, "WR": 2, "TE": 3,
                                            "K": 4, "DEF": 5}.get(p["position"], 6), p["name"]))
        apd = ap.get(rid)
        # By the roster the decision fixed. A row decided before that
        # existed is matched by text against today's slug or name, which is
        # what it always was and the only thing it can be.
        awards = [{"name": AWARD_NAMES.get(a["award_key"], a["award_key"]), "issue": a["issue"]}
                  for a in published_awards
                  if (a.get("winner_roster_id") == rid
                      if a.get("winner_roster_id") is not None
                      else a.get("winner") in (slugs[rid], nm))]
        mentions = league_mentions(snaps, nm, rid, name_tokens, tokens_for=_tokens_for)
        # "Last time we talked about you" was false while the only issue on
        # file is the current one, and it is machine copy borrowing his
        # first person. The heading now says which case it is.
        newest = snaps[0]["issue_key"] if snaps else None
        for _m in mentions:
            _m["current"] = bool(newest and _m.get("issue_key") == newest)
        sw = strengths_weaknesses(profile, rid)
        positional_rows = []
        for pos in profile["positions"]:
            rank = profile["ranks"][pos][rid]
            t = profile["teams"][rid][pos]
            nuance = None
            if t["fragility"] >= 0.6 and t["count"] > 1:
                nuance = f"{int(t['fragility'] * 100)}% of the room is {t['top_player']}"
            elif (profile["starter_ranks"][pos][rid] <= round(0.4 * profile["n"])
                  and profile["depth_ranks"][pos][rid] >= round(0.8 * profile["n"])):
                nuance = "starters carry it; depth is thin"
            positional_rows.append({"pos": pos, "rank": rank, "n": profile["n"],
                                    "label": label_for_rank(rank, profile["n"]),
                                    "nuance": nuance})
        trend_lines = []
        if form and rid in form:
            f = form[rid]
            trend_lines.append(f"#{f['rank']} scoring over the last {f['window_label']}")
        if rid in streak_map:
            s_ = streak_map[rid]
            trend_lines.append(f"{s_['length']} straight weeks of {s_['kind']}")
        trend_lines += deltas.get(rid, [])[:2]
        playoff_line = None
        if outlook.get("stage") == "too_early":
            playoff_line = outlook["note"]
        elif "teams" in outlook and rid in outlook["teams"]:
            t_ = outlook["teams"][rid]
            playoff_line = (t_["band"] if outlook["stage"] == "bands"
                            else f"{t_['odds']:.0%} ({t_['band']})")
        # The newest three. The rows are newest first, and `[-3:]` kept the
        # three OLDEST, so a team page read its August claims as its key
        # moves all season and the briefing's key move was the first one.
        moves_ctx = [_move_ctx(m) for m in tx_by_rid.get(rid, [])[:3]]
        from leaguepage.leverage import rooting_interest

        rooting = []
        for r_ in rooting_interest(storage, league, week, rid):
            rooting.append({
                "for": public_names.get(r_["root_for"], ""),
                "for_slug": slugs.get(r_["root_for"]),
                "against": public_names.get(r_["against"], ""),
                "against_slug": slugs.get(r_["against"]),
                "swing": f"{r_['swing']:.0%}",
            })
        e_str, e_weak = editorial_strengths(profile, rid, sw)
        model_rank = next((row["rank"] for row in board["rows"]
                           if row["roster_id"] == rid), None)
        # This week's game and the other side of it, by roster id. This
        # used to split the card's "A vs B" label and match the other half
        # against every public name, which is a join on display text: two
        # teams with one name sent the reader to the wrong page.
        mine = view_for_roster(views, rid)
        opp = mine.opponent_of(rid) if mine else None
        next_card = ({"names": mine.names, "anchor": mine.anchor,
                      "opponent": {"name": opp.name, "slug": opp.slug},
                      # The link beside this says "on the board", so the
                      # note does not say it too.
                      "note": (", ".join(mine.tags) if mine.tags else
                               ("final" if mine.final and mine.score else
                                "in progress" if mine.score else f"week {week}"))}
                     if mine and opp else None)
        briefing = build_briefing(
            # Preseason standings position is an arbitrary tiebreak among 0-0
            # teams, so the briefing shows the model board's rank instead.
            state=front_state, name=nm, record=rec,
            standing=st if weeks_played_league else model_rank,
            weeks_played=weeks_played_league, profile=profile, rid=rid,
            form=(form or {}).get(rid), streak=streak_map.get(rid),
            all_play=apd,
            playoff_line=playoff_line if weeks_played_league else None,
            playoff_delta=next((d for d in deltas.get(rid, [])
                                if d.startswith("playoff")), None),
            key_moves=moves_ctx, next_matchup=next_card,
            deltas=deltas.get(rid, []), receipts=team_receipts_by_rid.get(rid, []))
        # The card is about this week and this reader: what happened, what
        # is next, where the paper named them, the one thing that changed
        # and the one thing to watch. It used to carry a template storyline
        # (one sentence on 18 of 22 cards), a playoff placeholder on all 22,
        # and a Strength row from August's ranks; none of those was news.
        lw_ = last_week_by_rid.get(rid)
        last_card = None
        if lw_:
            last_card = {
                "verb": {"W": "Won", "L": "Lost", "T": "Tied"}[lw_["result"]],
                "score": lw_["score"], "week": lw_["week"],
                "opponent": lw_["opponent"], "opponent_slug": lw_.get("opponent_slug"),
                "median": next((c_ for c_ in lw_["context"] if "median" in c_), None),
                "outscored": lw_["outscored"], "field": lw_["field"],
            }
        my_card = card_by_key.get(mine.key) if mine else None
        rank_move = rank_move_by_rid.get(rid)
        new_move = fresh_move(rid, lw_["week"] if lw_ else None)
        changed = None
        if rank_move:
            changed = (f"The Commissioner's ranking moved them {rank_move['movement']}, "
                       f"to {_ordinal(rank_move['rank'])}, since the {rank_move['since']} board")
        elif new_move:
            changed = new_move["line"]
        elif deltas.get(rid):
            changed = deltas[rid][0]
        position_bits = [briefing.get("position")]
        if apd:
            position_bits.append(f"{apd['wins']}-{apd['losses']} against everybody")
        if outlook.get("stage") not in (None, "too_early") and playoff_line:
            position_bits.append(playoff_line)
        myteam_cards.append({
            "slug": slugs[rid], "name": nm,
            "position": " · ".join(b_ for b_ in position_bits if b_),
            "last": last_card,
            "next": briefing.get("next"),
            # His own opening sentence about this game, once the preview is
            # published; the card never writes a pressure point of its own.
            "pressure": (my_card or {}).get("excerpt"),
            "named": named_newest.get(slugs[rid]),
            "changed": changed,
            "watch": (briefing.get("watch") or [None])[0],
            "stake": _own_stake(leverage_teams.get(rid), public_names, next_card),
            "receipt": (briefing.get("receipts") or [None])[0],
        })
        render(f"team/{slugs[rid]}/index.html", "public/team.html", 3,
               # The briefing and the move readings are arithmetic over
               # synced data; the page says so under each heading.
               brief_provenance=provenance.describe_machine("team-brief"),
               moves_provenance=(provenance.describe_machine("roster-analysis")
                                 if moves_ctx else None),
               description=(f"{nm}: {rec['wins']}-{rec['losses']}, "
                            f"{rec['fpts']:g} points for, positional room ranks, "
                            f"draft recap and what changed."),
               team={"name": nm, "slug": slugs[rid],
                     "record": f"{rec['wins']}-{rec['losses']}",
                     "standing": st, "pf": rec["fpts"],
                     "co_managed": bool(r.get("co_owners")),
                     "coalition": _coalition_card(coalitions, league, rid),
                     "score_history": scores.get(rid, []),
                     "all_play": f"{apd['wins']}-{apd['losses']}" if apd else None,
                     "awards": awards, "roster": roster_players,
                     "mentions": mentions,
                     "positional": positional_rows,
                     "strengths": e_str,
                     "weaknesses": e_weak,
                     # Preseason team_outlook is exactly the strengths and
                     # weaknesses already printed above it; only show it once
                     # it carries something those lines do not.
                     "outlook_signals": [
                         s_ for s_ in team_outlook(storage, league, season, rid,
                                                   week, profile=profile)
                         if s_ not in e_str and s_ not in e_weak],
                     "trend": trend_lines,
                     "playoff": playoff_line,
                     "key_moves": moves_ctx,
                     "draft_recap": recap_by_rid.get(rid),
                     "last_week": last_week_by_rid.get(rid),
                     "league_size": league_size,
                     "briefing": briefing,
                     "sections": section_order(front_state),
                     "rooting": rooting,
                     # Disco drafts no kickers or defenses, so the K/DEF
                     # disclosure was boilerplate from the other league,
                     # printed twelve times.
                     "has_special_teams": any(
                         p_ not in SKILL_POSITIONS for p_ in profile["positions"]),
                     "own_stake": _own_stake(leverage_teams.get(rid),
                                             public_names, next_card),
                     "stage": profile["stage"]},
               current_nav=None)
    render("teams/index.html", "public/teams.html", 2,
           weeks_played=weeks_played_league,
           description=(f"Every roster in {league.display_name} side by side, "
                        f"ranked room by room across "
                        f"{', '.join(profile['positions'])}."),
           teams=team_cards, positions=profile["positions"],
           stage=profile["stage"], current_nav="Teams")

    # transactions (Force Flow): analytical reading + full reference log
    log, meaningful = [], []
    for row in tx_rows:
        ctx = _move_ctx(row)
        log.append(ctx)
        if row.get("significant"):
            meaningful.append(ctx)
    meaningful.sort(key=lambda m: -m["priority"])
    # The Commissioner's own selections, read back from the story decisions
    # behind each published issue rather than from the prose those issues
    # printed. Team identity arrives as roster ids, never as a guess.
    editorial_groups = moves_that_mattered(
        storage, league, tx_rows=tx_rows, snaps=snaps, names=public_by_rid,
        render_md=_render_md)
    # The reading of the moves is arithmetic over synced data, not a
    # language model, so it says that rather than wearing a Claude badge it
    # has not earned.
    ff_prov = provenance.describe_machine("transactions") if meaningful else None
    # What the market said: prices and counts from every claim, completed
    # and failed, with fixed labels and no losing bidder named.
    from leaguepage.wire_ledger import ledger as wire_ledger

    wire = wire_ledger(storage, league, public_by_rid) if log else None
    render("transactions/index.html", "public/transactions.html", 2,
           force_flow_provenance=ff_prov,
           description=(f"Every completed add, drop and trade in "
                        f"{league.display_name}, with what each move was reading "
                        f"and what it cost."),
           log=log, meaningful=meaningful, wire=wire,
           editorial_groups=editorial_groups,
           current_nav="Force Flow")

    # draft page
    analysis = draft_analysis
    board, team_sections, status_line, prov = [], [], "", None
    reaches_ctx, steals_ctx, st_ctx = [], [], []
    draft_meta: list[tuple[str, str]] = []
    if analysis and analysis["picks"]:
        prov = analysis.get("adp_provenance")
        status_line = (f"{analysis['pick_count']} of {analysis.get('expected_pick_count') or '?'} picks "
                       f"({analysis['draft_status']}); {analysis['total_teams']} teams, "
                       f"{analysis['rounds']} rounds, {analysis['draft_type']}.")
        # The same facts as a strip of labelled figures, which is how a
        # data page introduces itself. The sentence stays for the
        # description tag and for anything that still reads it.
        draft_meta = [
            ("Status", str(analysis["draft_status"]).replace("_", " ")),
            ("Picks", f"{analysis['pick_count']} of "
                      f"{analysis.get('expected_pick_count') or '?'}"),
            ("Teams", str(analysis["total_teams"])),
            ("Rounds", str(analysis["rounds"])),
            ("Format", str(analysis["draft_type"]).replace("_", " ")),
        ]
        rid_by_slug = {t["team_slug"]: t["roster_id"] for t in analysis["teams"]}
        public_of = {t["team_slug"]: (names[rid_by_slug[t["team_slug"]]]["name"]
                                      or f"Roster {rid_by_slug[t['team_slug']]}")
                     for t in analysis["teams"]}
        for p in analysis["picks"]:
            board.append({**{k: p[k] for k in ("pick_no", "round", "name", "position",
                                               "nfl_team", "adp", "delta")},
                          "team": public_of.get(p["team_slug"], p["team_slug"]),
                          "team_slug": p["team_slug"],
                          "dv": classify_pick(p["delta"], league_size,
                                              off_board=p.get("off_board", False))})
        for t in analysis["teams"]:
            team_sections.append({
                # Two different slugs, on purpose. `slug` is the draft
                # analysis's own and is the in-page anchor. `page_slug` is
                # the site's team-page slug, and using the first one for the
                # href sent all 22 of these links to a 404.
                "slug": t["team_slug"], "name": public_of[t["team_slug"]],
                "page_slug": slugs.get(t["roster_id"]),
                "position_counts": ", ".join(f"{n} {pos}" for pos, n in t["position_counts"].items()),
                "picks": recap_by_rid.get(t["roster_id"], {}).get("picks", []),
            })

        def _headline_ctx(p: dict, *, st_context: bool = False) -> dict:
            from leaguepage.draft_value import position_order_context

            return {"name": p["name"], "pick_no": p["pick_no"], "adp": p["adp"],
                    "team": public_of.get(p["team_slug"], p["team_slug"]),
                    "team_slug": p["team_slug"],
                    "dv": classify_pick(p["delta"], league_size,
                                        off_board=p.get("off_board", False)),
                    "context": (position_order_context(
                        load_adp_for_league(league), analysis["picks"], p)
                        if st_context else None)}

        from leaguepage.draft_value import headline_deviations

        hd = headline_deviations(analysis["picks"], league_size)
        reaches_ctx = [_headline_ctx(p) for p in hd["skill_reaches"]]
        steals_ctx = [_headline_ctx(p) for p in hd["skill_steals"]]
        st_ctx = [_headline_ctx(p, st_context=True)
                  for p in hd["special_teams"]]
    recap = next((s for s in snaps if s["issue_key"] == "draft"), None)
    render("draft/index.html", "public/draft.html", 2,
           description=_draft_description(league, analysis),
           board=board, team_sections=team_sections, status_line=status_line,
           draft_meta=draft_meta,
           reaches=reaches_ctx, steals=steals_ctx, special_teams=st_ctx,
           league_size=league_size,
           adp_provenance=prov, recap_href=recap["href"] if recap else None,
           current_nav="Draft")

    # black box
    records = []
    all_rows = [(rid, wk, pts) for rid, rows in scores.items() for wk, pts in rows]
    weeks_seen = sorted({wk for _, wk, _ in all_rows})
    population = (f"weeks {weeks_seen[0]}-{weeks_seen[-1]}, {season} season, this league only"
                  if len(weeks_seen) >= 3 else None)
    if population:
        hi = max(all_rows, key=lambda x: x[2])
        lo = min(all_rows, key=lambda x: x[2])
        records = [
            {"id": "high-week", "label": "Highest single-week score",
             "holder": names[hi[0]]["name"] or f"Roster {hi[0]}",
             "value": f"{hi[2]:g}", "when": f"week {hi[1]}"},
            {"id": "low-week", "label": "Lowest single-week score",
             "holder": names[lo[0]]["name"] or f"Roster {lo[0]}",
             "value": f"{lo[2]:g}", "when": f"week {lo[1]}"},
        ]
        # The interesting question about a record is who is near it. A table
        # of settled marks is a leaderboard footnote; a mark with somebody
        # four points off it is a thing to watch on Sunday.
        latest_wk = max(wk for _, wk, _ in all_rows)
        latest = [(rid, pts) for rid, wk, pts in all_rows if wk == latest_wk]
        if latest:
            best = max(latest, key=lambda x: x[1])
            if best[1] < hi[2]:
                records.append({
                    "id": "closest", "label": "Closest to the high mark",
                    "holder": names[best[0]]["name"] or f"Roster {best[0]}",
                    "value": f"{hi[2] - best[1]:.1f} short",
                    "when": f"week {latest_wk}"})
        margins = []
        for wk in sorted({w for _, w, _ in all_rows}):
            by_mid: dict[int, list[tuple[int, float]]] = defaultdict(list)
            for row in storage.get_matchups(league.league_id, wk):
                if row.get("matchup_id") is not None and (row.get("points") or 0) > 0:
                    by_mid[row["matchup_id"]].append((row["roster_id"],
                                                      float(row["points"])))
            for pair in by_mid.values():
                if len(pair) == 2:
                    a, b = sorted(pair, key=lambda x: -x[1])
                    margins.append((abs(a[1] - b[1]), wk, a[0], b[0]))
        if margins:
            widest = max(margins)
            closest = min(margins)
            records.append({
                "id": "widest-margin", "label": "Widest margin",
                "holder": names[widest[2]]["name"] or f"Roster {widest[2]}",
                "value": f"{widest[0]:.1f}", "when": f"week {widest[1]}"})
            records.append({
                "id": "closest-margin", "label": "Narrowest margin",
                "holder": names[closest[2]]["name"] or f"Roster {closest[2]}",
                "value": f"{closest[0]:.1f}", "when": f"week {closest[1]}"})
    from leaguepage.model_views import black_box_preview

    render("black-box/index.html", "public/blackbox.html", 2,
           description=(f"Season records and standing marks in "
                        f"{league.display_name}, {_through(weeks_played_league)}."),
           records=records, population=population,
           archive_depth=_archive_depth(storage, league),
           watching=black_box_preview(profile=profile,
                                      names={rid: v["name"] or f"Roster {rid}"
                                             for rid, v in names.items()},
                                      reaches=reaches_ctx, steals=steals_ctx,
                                      weeks_played=weeks_played_league),
           editorial_sections=_published_module_sections(snaps, "blackbox"),
           current_nav="Black Box")

    # archive (published + imported historical, verbatim)
    scope = {"disco": [("disco", "Disco Chat — historical issues"),
                       ("daddy", "Big Daddy AF — predecessor-league issues")],
             "surfeit": []}.get(league.slug, [])
    historical_groups = []
    rendered_slugs: set[str] = set()
    for slug_key, title in scope:
        items = [i for i in storage.list_archive_issues(slug_key)]
        by_season: dict[str, list[dict]] = defaultdict(list)
        for it in items:
            by_season[it["season"] or "Undated"].append(it)
        # Fourteen of forty-two Disco issues carry a title whose year is one
        # ahead of the season the file itself declares, so the archive listed
        # "2023 Disco Week 1" under a 2023 heading that was really 2022. The
        # masthead volume line agrees with the frontmatter, not the title, and
        # the archive is source data nobody should be silently rewriting -- so
        # the LABEL is the indexed season and week, and the original title
        # stays beside it when it disagrees.
        for rows_ in by_season.values():
            for it in rows_:
                it["label"] = _archive_label(it)
                it["permalink"] = _archive.permalink_href(it["source_path"])
                # Only a title claiming a DIFFERENT year is worth showing.
                # A title with no year in it ("Disco 12") disagrees with
                # nothing, and printing it as a discrepancy is noise.
                years = re.findall(r"\b(20\d\d)\b", it.get("title") or "")
                it["title_differs"] = bool(
                    it.get("season") and years and it["season"] not in years)
        seasons = sorted(by_season.items(), key=lambda kv: kv[0], reverse=True)
        historical_groups.append({"title": title, "seasons": seasons})
        # Chronological, so previous and next mean what a reader expects.
        # Fifty-five issues with one link each is a corpus nobody can browse.
        ordered = sorted(items, key=lambda i: (i["season"] or "", i["week"] or 0,
                                               i["issue_id"]))
        for pos, it in enumerate(ordered):
            full = storage.get_archive_issue(it["issue_id"]) or {}
            paragraphs = [p.strip() for p in re.split(r"\n\s*\n", full.get("body") or "")
                          if p.strip()]
            origin = "Disco Chat" if slug_key == "disco" else "Big Daddy AF"

            def _sib(offset: int, _pos=pos, _all=ordered) -> dict | None:
                j = _pos + offset
                if not (0 <= j < len(_all)):
                    return None
                return {"title": _all[j]["title"],
                        "href": _archive.permalink_href(_all[j]["source_path"])}

            rendered_slugs.add(_archive.permalink(it["source_path"]))
            render(_archive.permalink_href(it["source_path"]),
                   "public/archive_issue.html", 3,
                   description=(f"{it['title']} \u2014 from the {origin} archive."),
                   og_type="article",
                   item={"title": it["title"], "season": it["season"], "week": it["week"],
                         "origin": origin, "paragraphs": paragraphs},
                   prev_issue=_sib(-1), next_issue=_sib(1),
                   current_nav="Archive")
    # archive/a<id>/ was the public address until the ids turned out to be
    # SQLite assignment order. Those links are in a group chat, so each old
    # path stays as a redirect stub -- built from archive/legacy_urls.json,
    # which is in git, because the ids that went out live in a database
    # that is gitignored and reassigns them on any re-import.
    # Only for issues THIS league actually publishes: the archive is scoped
    # (Surfeit has none of it), and a stub pointing at a page this league
    # never renders is a 404 with extra steps.
    for legacy_id, slug in _archive.legacy_redirects().items():
        if slug in rendered_slugs:
            _write(out_dir, f"{league.slug}/archive/a{legacy_id}/index.html",
                   _redirect_html(f"../issue/{slug}/"), pages)

    # Six seasons of titles, read out of the mastheads that recorded them at
    # the time (checked against Sleeper's brackets: league_history
    # crosscheck). Names resolve to team pages only where
    # a CONFIRMED alias says who they are.
    from leaguepage.archive_records import (drop_private_names, ledger_note,
                                            resolve_handles, season_ledger)
    from leaguepage.editorial import load_managers, manager_for_roster

    _managers = load_managers()
    ledger = resolve_handles(
        drop_private_names(season_ledger(storage, league),
                           _private_handles(sorted(public_names.values()))),
        [{"roster_id": rid, "team_slug": slugs.get(rid),
          "manager_keys": manager_for_roster(_managers, league.slug, rid)}
         for rid in names],
        _managers)
    # Seasons recovered from the records printed in the previews rather
    # than from any stated result (2021's 52 games all match Sleeper, which
    # turned out to reach back that far after all). Inference, labelled
    # as inference; a season whose names are not all publishable does not
    # ship at all, because publishing half of it misstates every record.
    from leaguepage.archive_results import (coverage_note, drop_private_results,
                                            resolve_result_teams, season_results,
                                            standings_rows, title_tension,
                                            weeks_rows)

    _result_teams = [{"roster_id": rid, "team_slug": slugs.get(rid),
                      "manager_keys": manager_for_roster(_managers, league.slug, rid)}
                     for rid in names]
    reconstructed = []
    for _rec in drop_private_results(
            season_results(storage, league),
            _private_handles(sorted(public_names.values()))):
        _slugs = resolve_result_teams(_rec, _result_teams, _managers)
        _rows = standings_rows(_rec)
        reconstructed.append({
            "season": _rec["season"],
            "note": coverage_note(_rec),
            # Two independent readings of the same archive. Where they
            # disagree about who had the season, that is the story.
            "tension": title_tension(_rows, _rec["season"], ledger),
            "standings": _rows,
            "weeks": weeks_rows(_rec),
            "slugs": _slugs,
            "sources": sorted({i for r in _rec["results"] for i in r["from_issues"]}),
        })
    render("archive/index.html", "public/archive.html", 2,
           description=(f"Every issue of {league.display_name} on the record, "
                        f"newest first."),
           published=snaps, historical_groups=historical_groups,
           ledger=ledger, ledger_note=ledger_note(ledger),
           reconstructed=reconstructed,
           current_nav="Archive")

    # league home (front page) — season-state aware editorial hierarchy
    from leaguepage import front_page, public_stream
    from leaguepage.change_inbox import build_inbox

    # Nothing about a receipt may reach the build without passing the gate:
    # provenance, the paraphrase rule, private fields and stale identity are
    # blockers here exactly as they are inside an issue.
    from leaguepage import pubqa as _qa
    from leaguepage.takes import public_receipts as _pub_receipts

    _rq = _qa.build_context(storage, league, season, "public-receipts")
    _receipt_findings = _qa.check_receipts(
        [dict(r, presented_as_quote=r["verbatim"]) for r in
         _pub_receipts(storage, league, season, public_names)], _rq)
    for _f in _receipt_findings:
        if _f.severity == _qa.BLOCKER:
            raise RuntimeError(
                f"receipt gate: {_f.title} — {_f.detail}")
        warnings.append(f"{league.slug}: receipt warning — {_f.title}")
    # One importance model. The front page curates the public subset of
    # the Change Inbox's ranking -- the same items, the same scores, the
    # Commissioner's decisions on top -- and scores nothing of its own.
    board = build_inbox(storage, league, season)
    issue_hrefs = {week_of(str(s.get("issue_key", ""))): s["href"] for s in snaps
                   if week_of(str(s.get("issue_key", ""))) is not None}
    front = front_page.build({
        "week": week,
        "weeks_played": weeks_played_league,
        "baseline_weeks_played": board.get("baseline_weeks_played"),
        "in_progress_week": live_week,
        "playoff_week_start": (league_data.get("settings") or {}).get("playoff_week_start"),
        "author_roster_id": league.author_roster_id,
        "last_sync": storage.get_meta("last_sync_at"),
        "names": {rid: v["name"] or f"Roster {rid}" for rid, v in names.items()},
        "slugs": slugs,
        "profile": profile,
        "items": public_stream.public_items(board["items"], slugs=slugs,
                                            issue_hrefs=issue_hrefs),
    })
    # The five numbers from the last completed week that anybody would
    # repeat out loud. Facts, not awards: naming a winner is the
    # Commissioner's job and this build step does not do it for him.
    from leaguepage.week_leaders import week_leaders

    leaders_week = weeks_played_league
    leaders = (week_leaders(storage, league, leaders_week, public_names, slugs)
               if leaders_week else [])
    render("index.html", "public/home.html", 1,
           myteam=sorted(myteam_cards, key=lambda t: t["name"].lower()),
           cards=cards, week=week,
           leaders=leaders, leaders_week=leaders_week,
           description=_home_description(league, front, latest_ctx,
                                         weeks_played_league, week),
           latest=latest_ctx, standings=standings, published=snaps,
           front=front, current_nav="Home")


def build_site(
    storage: Storage,
    *,
    out_dir: Path | None = None,
    published_dir: Path | None = None,
    editorial_dir: Path | None = None,
    leagues: list[League] | None = None,
    preview_issues: dict[str, str] | None = None,
) -> dict:
    out = out_dir or DIST_DIR
    if out.exists():
        try:
            shutil.rmtree(out)
        except PermissionError:
            # Windows: a shell/CLI parked inside dist holds the root dir open.
            # Its contents still delete; clear them and reuse the directory.
            for child in out.iterdir():
                shutil.rmtree(child) if child.is_dir() else child.unlink()
    out.mkdir(parents=True, exist_ok=True)
    env = _env()
    pages: list[str] = []
    warnings: list[str] = []
    published_names: set[str] = set()
    # One build, one computation of each read, the same way a Desk GET
    # gets it: the build asked for the week, the positional profile and the
    # draft analysis several times per league (once for the pages, again
    # for the inbox behind the front page). Measured on live data: 25,465
    # SQL statements to 3,927, every page byte-identical.
    from leaguepage import request_memo

    token = request_memo.begin()
    try:
        for league in (leagues or LEAGUES):
            for v in resolve_public_names(storage, league).values():
                if v.get("name"):
                    published_names.add(v["name"])
            build_league(storage, league, env, out, pages, warnings,
                         published_dir=published_dir or PUBLISHED_DIR,
                         editorial_dir=editorial_dir,
                         preview_issue=(preview_issues or {}).get(league.slug))
    finally:
        request_memo.end(token)
    _write(out, "index.html",
           env.get_template("public/root.html").render(site_url=SITE_URL), pages)
    from leaguepage.desk_site import read_about

    _write(out, "about/index.html",
           env.get_template("public/about.html").render(
               site_url=SITE_URL, support_url=SUPPORT_URL,
               support_label=SUPPORT_LABEL,
               about_html=_render_md(read_about(editorial_dir))), pages)
    # One stylesheet per theme, written once and cached, instead of the whole
    # thing inlined into all 98 documents. It was 728KB of the build's 1.9MB
    # of HTML, and 74% of the bytes on the smallest pages, re-sent on every
    # click through a fifty-five issue archive.
    assets_dir = out / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    css_tpl = env.get_template("public/_site_css.html")
    for league in leagues or LEAGUES:
        (assets_dir / f"{league.slug}.css").write_text(
            css_tpl.render(league=league), encoding="utf-8")
        pages.append(f"assets/{league.slug}.css")
    # The league-select page does not extend base.html and carries its own
    # twenty-five lines; a third stylesheet for one page nothing else shares
    # would cost a request to save a kilobyte.
    if STATIC_DIR.is_dir():
        assets = out / "assets"
        assets.mkdir(parents=True, exist_ok=True)
        # Copy only what the built pages actually ask for, and only in the
        # shapes a public site has any use for. Copying the directory
        # wholesale shipped a 176KB logo no page references, and would ship
        # a roster export or a stray database dropped in here with no
        # inspection at all: the audit skips file types it cannot read.
        rendered = "\n".join(p.read_text(encoding="utf-8", errors="ignore")
                             for p in out.rglob("*.html"))
        for f in sorted(STATIC_DIR.iterdir()):
            if not f.is_file():
                continue
            if f.suffix.lower() not in PUBLISHABLE_ASSETS:
                warnings.append(f"static/{f.name}: not a publishable asset type; skipped")
                continue
            if f"assets/{f.name}" not in rendered:
                warnings.append(f"static/{f.name}: referenced by no page; not deployed")
                continue
            shutil.copy2(f, assets / f.name)
    # The audit needs these to tell a manager's private alias from the
    # nickname he put in his own team name.
    return {"out_dir": out, "pages": pages, "warnings": warnings,
            "public_names": sorted(published_names)}


# ------------------------------------------------------------------ audit

# The only file shapes a static public site has a reason to serve. Anything
# else in static/ is either a mistake or a private file in the wrong place.
PUBLISHABLE_ASSETS = (".js", ".css", ".png", ".jpg", ".jpeg", ".svg", ".webp",
                      ".woff2", ".ico")

AUDITED_SUFFIXES = (".html", ".htm", ".js", ".json", ".txt", ".xml", ".css", ".md", ".svg")

# A stylesheet keyword is not a person, so the name scan reads what a
# reader can read. Two alternatives rather than one backreference,
# because the pattern is easier to check that way.
_SCRIPT_OR_STYLE_RE = re.compile(
    r"<style[^>]*>.*?</style[^>]*>|<script[^>]*>.*?</script[^>]*>",
    re.S | re.I)


def _is_author(entry: dict) -> bool:
    """The Commissioner's own manager entry: the one whose roster is the
    author roster in any league (config, not a name match)."""
    from leaguepage.config import LEAGUES

    leagues = entry.get("leagues") or {}
    return any(isinstance(leagues.get(lg.slug), dict)
               and leagues[lg.slug].get("roster_id") == lg.author_roster_id
               for lg in LEAGUES)


def _private_handles(public_names: list[str] | None = None) -> list[str]:
    """Every name a manager is known by locally that he has not already
    published himself.

    Only Sleeper handles were read here, and aliases are precisely where
    real first names and nicknames live — so the strings most likely to
    identify somebody were the ones the audit could not see.

    The catch is that half of those aliases are *not* private: managers put
    their own nicknames in their team names, so "McLovin" is both an alias
    and part of "Statistical Anomalies (McLovin)". Scanning for aliases
    without subtracting the public names flagged 103 violations on a clean
    build. A name he published himself is his to publish, so anything
    appearing inside a current public team name is dropped.

    Aliases are therefore only scanned when the caller can say what the
    public names are. Without that list this returns handles alone, which is
    the behaviour that has always shipped.

    The Commissioner's own aliases are exempt. He signs the paper, and a
    nickname he calls himself in his own approved prose ("the commish") is
    a byline, not somebody else's name reaching the public. His Sleeper
    handle and display name stay private like everyone's: those are account
    identifiers, not names he writes under.
    """
    from leaguepage.config import EDITORIAL_DIR

    path = EDITORIAL_DIR / "managers.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    is_published = published_matcher(list(public_names or []))
    out: set[str] = set()
    for key, m in data.items():
        if not isinstance(m, dict):
            continue
        candidates = [key, m.get("display_name")]
        if public_names is not None and not _is_author(m):
            for field in ("aliases", "unverified_aliases"):
                v = m.get(field)
                if isinstance(v, list):
                    candidates += [x for x in v if isinstance(x, str)]
                elif isinstance(v, str):
                    candidates.append(v)
        for c in candidates:
            if c and len(c) >= MIN_HANDLE_LEN and not is_published(c):
                out.add(c)
    return sorted(out)


def audit_output(out_dir: Path, *, extra_forbidden: list[str] | None = None,
                 public_names: list[str] | None = None) -> list[str]:
    """Scan the built site for private material. Historical archive pages are
    exempt from the handle scan only (published newsletters are verbatim);
    every other check applies everywhere."""
    violations = []
    handles = _private_handles(public_names) + (extra_forbidden or [])
    for path in sorted(out_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in AUDITED_SUFFIXES:
            continue
        rel = path.relative_to(out_dir).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for marker in ALWAYS_FORBIDDEN:
            if marker in text:
                violations.append(f"{rel}: forbidden marker '{marker}'")
        for pattern, label in PRIVATE_PATTERNS:
            m = pattern.search(text)
            if m:
                # The finding names the class and where it is, never the
                # value: an audit report that quotes the secret has
                # published it again.
                violations.append(f"{rel}: {label} at offset {m.start()}")
        # Now that the stylesheet is a real file, the whole of it would be
        # scanned as prose, and a stylesheet is where `border:3px double`
        # lives. Names are looked for where a reader reads them. Credential
        # shapes above still scan every audited file including this one.
        if "/archive/issue/" not in f"/{rel}" and path.suffix.lower() != ".css":
            # Names are looked for in what a reader can read. A stylesheet
            # keyword is not a person: matching case-insensitively made
            # `border:3px double` a hit for a manager whose alias is
            # "Double". Credential shapes above still scan everything,
            # because a token inside a script really is published.
            prose = _SCRIPT_OR_STYLE_RE.sub(" ", text)
            for h in handles:
                # Case-insensitive and at word boundaries. Plain `h in text`
                # missed a lowercased mention of a private alias, and hit
                # inside longer words, so it was simultaneously too loose
                # and too tight.
                if handle_re(h).search(prose):
                    violations.append(f"{rel}: private handle '{h}'")
    return violations
