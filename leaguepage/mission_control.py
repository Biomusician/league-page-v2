"""What the Commissioner should do next, and what is stopping him.

The Desk home used to open on a SYNC button and two lines of status per
league: an issue status word, a draft status word, a pick count. All true,
none of it an answer to the question a person actually arrives with, which
is "where was I, and what is in my way this week".

So this computes the answer instead of the inputs. Per league:

* how stale the data is, in the units a person thinks in;
* how many things changed that he has not looked at, and how many of those
  are worth looking at;
* where the week's issue stands, section by section, as counts rather than
  a single word that hides eleven modules behind it;
* what would refuse to publish right now;
* and one next action, as a link.

The rule for the next action is that it names the earliest step that is
actually blocked. Telling somebody to publish while four sections are empty
is not guidance, it is a button.

Nothing here decides anything. It does not approve, include, exclude, or
publish; every count is a read, and every action is a link to the screen
where the Commissioner makes the call himself.
"""
from __future__ import annotations

from datetime import datetime, timezone

from leaguepage import publish, significance
from leaguepage.config import League
from leaguepage.storage import Storage

# Older than this and the board is describing a league that has moved on.
# One definition, in the module that owns the question: this used to be a
# second copy of the same number, and a threshold that exists twice is one
# that can disagree with itself -- the Desk home saying fresh while the
# source table beside it said stale.
from leaguepage.source_health import SYNC_STALE_HOURS
# An inbox item at or above this significance is worth a look now: the
# floor of significance's own "Strong" band, read from it rather than
# restated. A literal here was a threshold calibrated to the hand-rolled
# 40-100 scores the consolidation replaced, and it survived the change
# that moved the scale under it.
WORTH_A_LOOK = next(floor for floor, label in significance.BANDS
                    if label == "Strong")


def _last_change(storage: Storage, league_slug: str) -> dict | None:
    """When a reader last saw something new: the latest deploy that reached
    production, any issue. A read of the deploy records, nothing more."""
    from leaguepage import publish_jobs

    return publish_jobs.last_public_change(storage, league_slug)


def _age(stamp: str | None) -> tuple[float | None, str]:
    """Hours since an ISO timestamp, and how a person would say it."""
    if not stamp:
        return None, "never"
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None, "unknown"
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    hours = (datetime.now(timezone.utc) - when).total_seconds() / 3600
    if hours < 1:
        return hours, "just now"
    if hours < 24:
        return hours, f"{int(hours)}h ago"
    days = int(hours // 24)
    return hours, f"{days} day{'' if days == 1 else 's'} ago"


def _section_counts(storage: Storage, league: League, season: str,
                    issue_key: str, week: int | None) -> dict:
    """Included modules by lifecycle state. A single status word on the issue
    hides eleven modules behind it, which is exactly the thing that makes a
    Sunday evening feel longer than it is."""
    from leaguepage.issue_builder import module_states

    try:
        rows = [m for m in module_states(storage, league, season, issue_key,
                                         week=week) if m.get("included")]
    except Exception:                                   # noqa: BLE001
        # A missing editorial directory is a normal preseason state, not an
        # error worth taking the whole Desk home down for.
        return {"total": 0, "written": 0, "empty": 0, "rows": []}
    # Written, not approved: approval is no longer a publication state, so
    # counting it here would report a number that gates nothing.
    empty = sum(1 for m in rows if m.get("empty"))
    return {"total": len(rows), "written": len(rows) - empty, "empty": empty,
            "rows": rows}


def _blockers(storage: Storage, league: League, season: str,
              issue_key: str) -> list[str]:
    """What would refuse to publish, asked before he walks into it."""
    from leaguepage.issue_builder import BLOCKING_KINDS, assemble_issue

    try:
        result = assemble_issue(storage, league, season, issue_key,
                                enforce=False)
    except Exception as exc:                            # noqa: BLE001
        return [f"assembly failed: {type(exc).__name__}"]
    # The same filter the Issue Room applies. This returned every warning
    # the assembler raised, so the home said "6 would block publish" while
    # the Room, which publishes, said none would: the same disagreement the
    # 09-08 fix closed in the other direction.
    rows = result.get("warning_rows")
    if rows is None:
        return list(result.get("warnings") or [])
    return [w["text"] for w in rows if w.get("kind") in BLOCKING_KINDS]


def _triages(storage: Storage, league: League, season: str, week: int) -> bool:
    """Has he recorded a story decision on this issue or the last one?
    The draft issue counts as the one before week 1."""
    keys = [f"week-{week:02d}", f"week-{week - 1:02d}" if week > 1 else "draft"]
    for key in keys:
        try:
            if storage.get_story_decisions(league.slug, season, key):
                return True
        except Exception:                                # noqa: BLE001
            continue
    return False


def _source_health(storage: Storage, league: League, season: str,
                   week: int | None) -> dict:
    """The source table, or an empty one. A source that cannot be read is a
    row saying so, never a Desk home that fails to load."""
    from leaguepage import source_health

    try:
        return source_health.report(storage, league, season, week)
    except Exception as exc:                            # noqa: BLE001
        return {"rows": [], "worst": source_health.ERROR, "needs_action": [],
                "error": f"{type(exc).__name__}: {exc}"[:160]}


def league_status(storage: Storage, league: League) -> dict:
    """One league's answer to "where am I".

    Every number is a read. Nothing here approves, includes, excludes or
    publishes anything.
    """
    from leaguepage import change_inbox as ci
    from leaguepage import sync_jobs

    data = storage.get_league(league.league_id) or {}
    season = str(data.get("season") or "")
    week = int(storage.get_meta("current_week") or 1)
    issue_key = f"week-{week:02d}"

    hours, said = _age(storage.get_meta(sync_jobs.LAST_SYNC_KEY))
    out = {
        "league": league, "season": season, "week": week,
        "issue_key": issue_key,
        "sync_age": said,
        "last_change": _last_change(storage, league.slug),
        "sync_stale": hours is None or hours >= SYNC_STALE_HOURS,
        "undecided": 0, "worth_a_look": 0,
        "sections": {"total": 0, "written": 0, "empty": 0, "rows": []},
        "blockers": [],
        "next_action": None,
        # Every source the paper stands on, in the units a person thinks
        # in. The freshness machinery already existed; what did not exist
        # was one place showing it, which is how a five-day-old sync and a
        # month-old reference board both went unnoticed while the week was
        # being written off them.
        "sources": _source_health(storage, league, season, week),
    }
    if not season:
        out["next_action"] = {"text": "Sync Sleeper to pick up this league",
                              "href": "/commissioner#syncpanel",
                              "why": "no season on file"}
        return out

    board = ci.build_inbox(storage, league, season)
    undecided = [i for i in (board.get("items") or []) if not i.get("decision")]
    out["undecided"] = len(undecided)
    # The score lives under `significance`, and reading it from the top
    # level meant this counter was 0 on every league in every week since
    # it was written.
    out["worth_a_look"] = sum(
        1 for i in undecided
        if ((i.get("significance") or {}).get("score") or 0) >= WORTH_A_LOOK)

    out["sections"] = _section_counts(storage, league, season, issue_key, week)
    # Whether the inbox is part of his practice at all. No decision on the
    # current issue or the one before it means triage is not how he works
    # this week, and "Triage 46 items" as the next step is a rung he has
    # stepped over every week since the draft.
    out["triages"] = _triages(storage, league, season, week)
    issue = storage.get_issue(league.slug, season, issue_key)
    # Published is answered by published/, the directory the site renders
    # from, never by the row: the row is written after the file, and a
    # publish that lost it would otherwise show a shipped week as unshipped.
    out["published"] = publish.is_published(league.slug, season, issue_key)
    # `week_status`, not `issue_status`: the Desk home also carries the
    # DRAFT issue's status under that name, and one key meaning two
    # different issues on one dictionary is how a card ends up captioning
    # the wrong one.
    out["week_status"] = ("published" if out["published"]
                          else (issue or {}).get("status") or "not started")
    # Asked unconditionally. This used to skip a published issue, on the
    # reading that "what would block publishing" is moot once it has been
    # published -- but the Issue Room asks the same question of the same
    # assembler and answers it, so the two screens disagreed in public:
    # home said "0 would block publish" while the room said "BLOCKED · 8".
    # A published issue can still be republished as a correction, and the
    # same warnings would refuse it, so the honest answer is the count.
    out["blockers"] = _blockers(storage, league, season, issue_key)

    out["next_action"] = _next_action(out)
    return out


def _next_action(row: dict) -> dict:
    """The earliest step that is actually blocked.

    Ordering matters more than the wording. Suggesting "publish" while four
    sections are empty is not guidance; it is a button that will refuse.

    Staleness used to be the whole first rung, and on a weekly product that
    made "Sync Sleeper" the answer almost every time it was asked: the data
    is more than twenty hours old on any day that is not the day he last
    synced. It said that to both leagues while eight sections sat
    unapproved on an issue that had already been published.

    But the reason it was first is real -- triaging an inbox built from
    three-day-old rosters is work done twice -- so it keeps its priority
    over exactly the work that reads the data, and loses it over the work
    that does not. Reviewing prose already written, and an issue already
    out, do not get better by fetching yesterday's waivers again.
    """
    lg, season, week = row["league"], row["season"], row["week"]
    base = f"/commissioner/{lg.slug}/{season}"
    key = row["issue_key"]
    sec = row["sections"]
    # Filtered. The unfiltered board is both leagues at once -- 62KB of it
    # against 24KB -- and nothing in the Desk linked to the filter.
    inbox = f"/commissioner/inbox?league={lg.slug}"
    sync = {"text": "Sync Sleeper", "href": "/commissioner#syncpanel",
            "why": f"last sync {row['sync_age']}"}

    if row["sync_stale"] and (row["worth_a_look"] or sec["empty"]):
        return sync
    # Triage leads only for a commissioner who triages. A row that does
    # not say (an older caller, a test fixture) keeps the rung.
    if row["worth_a_look"] and row.get("triages", True):
        n = row["worth_a_look"]
        return {"text": f"Triage {n} item{'' if n == 1 else 's'} in the Change Inbox",
                "href": inbox,
                "why": f"{row['undecided']} undecided, {n} above the noise floor"}
    if sec["empty"]:
        n = sec["empty"]
        return {"text": f"Write {n} empty section{'' if n == 1 else 's'}",
                "href": f"{base}/issue/{key}/room",
                "why": f"{sec['written']} of {sec['total']} written"}
    if row["blockers"]:
        return {"text": f"Clear {len(row['blockers'])} publication blocker(s)",
                "href": f"{base}/issue/{key}/room",
                "why": row["blockers"][0][:120]}
    if sec["total"] and not row.get("published"):
        # The page, not the POST: `/issue/{key}/publish` answers a GET with
        # 405, and the Next link pointed there for weeks.
        return {"text": f"Preview and publish week {week}",
                "href": f"{base}/issue/{key}/edit/publish",
                "why": "nothing blocks it; the publish page lists anything that looks unread"}
    if row["sync_stale"]:
        return sync
    if row["undecided"]:
        return {"text": f"Clear {row['undecided']} inbox item(s)",
                "href": inbox, "why": "nothing urgent, but not empty"}
    if row.get("published"):
        return {"text": f"Week {week} is live", "href": f"{base}/issue/{key}/room",
                "why": "nothing is waiting on you"}
    return {"text": f"Open week {week}", "href": f"{base}/issue/{key}/room",
            "why": "nothing is waiting on you"}


def mission_control(storage: Storage, leagues: list[League]) -> list[dict]:
    return [league_status(storage, lg) for lg in leagues]
