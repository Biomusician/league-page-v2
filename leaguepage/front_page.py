"""The front page: what is new, what matters, what to read next.

The old league home was a newsletter excerpt, then a standings table, then
the archive — the same three modules in the same order in August as in
December. In August that table read 0-0 / 0.0 PF twelve times, which is a
row of zeroes where the most interesting week of the year should be.

So the front page is season-state-aware. `season_state()` decides which
half of the year the reader is in, and `curate()` decides which of the
week's stories the page carries. Nothing is padded: if only three items are
real, three items ship.

Importance is decided once, and not here. The Change Inbox ranks one stream
of items with `significance` -- named components, a horizon that closes a
week when its issue ships, the Commissioner's decisions on top -- and this
module used to run seven scorers of its own beside it: an integer weight per
builder, a regex receipt fallback that the takes ledger had already ruled
out, and a roster-construction search that duplicated `story_signals` with
a different threshold. On the live data the two orderings disagreed on
both leagues. The front page now CURATES the public subset of that one
ranking (`public_stream`): which families a season state shows at all,
what may lead, how many to run. It never re-scores.

Two rules the copy obeys everywhere in this module:

* **It never imitates the Commissioner.** No jokes, no analogies, no
  verdicts on people. It reads like an intelligent briefing, which is
  exactly what makes his voice worth more when it appears two inches below.
* **Every item goes somewhere.** An item without an `href` is not a story,
  it is a fact, and facts belong on the data pages.
"""
from __future__ import annotations

from leaguepage.draft_value import SKILL_POSITIONS
from leaguepage.significance import HISTORICAL

PRESEASON = "preseason"
OPENING = "opening"
MIDSEASON = "midseason"
PLAYOFF_RACE = "playoff_race"
POSTSEASON = "postseason"

STATE_LABELS = {
    PRESEASON: "Preseason",
    OPENING: "Opening weeks",
    MIDSEASON: "Midseason",
    PLAYOFF_RACE: "Playoff race",
    POSTSEASON: "Postseason",
}

# How many stories the front page will carry. Below the floor the briefing
# is suppressed entirely rather than shown half-empty.
MAX_ITEMS = 3
MIN_ITEMS = 2
OPENING_WEEKS = 3          # before this the table means very little
PLAYOFF_RACE_WINDOW = 4    # weeks before the playoffs when leverage leads

# Curation floors, in the ranking's own units. "Worth a line" is the band
# the scorer draws at 40, and a lead is at least that; nothing the page
# chooses can make a Minor item the most important thing that happened. A
# secondary may be a real minor item riding under a lead; below 20 is the
# long tail the inbox itself collapses.
LEAD_FLOOR = 40
SECONDARY_FLOOR = 20

# Which families a season state shows at all. Presentation, not importance:
# draft material is preseason furniture once games exist, a cutline before
# the race is a forecast nobody asked for, and standings movement over zero
# games is a tiebreak.
_DRAFT_KINDS = {"draft", "value"}
_RACE_KINDS = {"cutline", "playoff"}
_RESULT_KINDS = {"standings", "leader", "cellar", "form", "upset", "blowout",
                 "narrow", "record"}
# The promotional slots. A team is named here for being interesting, not
# for anything that happened, and the author does not headline his own
# newsletter: same rule as FEATURE prominence on matchups. His own picks
# are not the boldest call or the best value on his own front page either;
# a move he made is still news and may ride along.
_PROMOTIONAL_KINDS = {"watch", "form", "draft", "value"}
# Families measured against the Desk's baseline: what changed since the last
# published issue. That is this week only while the issue is a week old.
# After ten unpublished weeks the page ran a week-2 upset, a leader change
# since September and a week-10 blowout under "Also this week".
_SINCE_BASELINE = {"upset", "leader", "cellar", "standings", "playoff", "room",
                   "record"}


def season_state(weeks_played: int, week: int, playoff_week_start: int | None) -> str:
    """Which half of the year the reader is in.

    Driven by games actually played, never by the calendar: a league whose
    week counter has advanced but whose matchups are all zeroes is still
    preseason as far as a reader is concerned."""
    if weeks_played <= 0:
        return PRESEASON
    start = int(playoff_week_start or 15)
    if week >= start:
        return POSTSEASON
    if weeks_played < OPENING_WEEKS:
        return OPENING
    if week >= start - PLAYOFF_RACE_WINDOW:
        return PLAYOFF_RACE
    return MIDSEASON


def freshness_line(state: str, weeks_played: int, week: int,
                   last_sync: str | None, in_progress_week: int | None = None) -> str:
    """One line telling a visitor whether the site knows what they know.

    A week under way is named as under way. The alternative is what this
    site did before: drop the half-played week out of every number and
    leave the reader to wonder why the paper had gone quiet a week.
    """
    synced = f" · synced {last_sync[:10]}" if last_sync else ""
    live = f" · Week {in_progress_week} in progress" if in_progress_week else ""
    if state == PRESEASON:
        return f"Preseason · no games played yet{live}{synced}"
    if state == POSTSEASON:
        return f"Postseason · through week {weeks_played}{live}{synced}"
    return f"Complete through Week {weeks_played}{live}{synced}"


# --------------------------------------------------------------- curation


def _allowed(kind: str, state: str) -> bool:
    if kind in _DRAFT_KINDS:
        return state in (PRESEASON, OPENING)
    if kind in _RACE_KINDS:
        return state in (PLAYOFF_RACE, POSTSEASON)
    if kind in _RESULT_KINDS:
        return state != PRESEASON
    return True


def _this_week(item: dict, weeks_played: int | None,
               baseline_weeks_played: int | None) -> bool:
    """Whether the item is about the newest finished week (or later).

    Without `weeks_played` nothing is filtered. An item that names an
    older week the paper never covered is not this week's news; one it did
    cover is context and may ride along (HISTORICAL horizon, which `curate`
    already keeps out of the lead). A baseline family needs its baseline to
    be the week before; a missing baseline produced no such item at all.
    """
    if not weeks_played:
        return True
    week = item.get("week")
    if (week is not None and int(week) < weeks_played
            and item.get("horizon") != HISTORICAL):
        return False
    if item["kind"] in _SINCE_BASELINE and baseline_weeks_played is not None:
        return int(baseline_weeks_played) >= weeks_played - 1
    return True


def _about_the_author(item: dict, author_roster_id: int | None) -> bool:
    return (author_roster_id is not None
            and [int(r) for r in (item.get("roster_ids") or [])] == [int(author_roster_id)])


def curate(items: list[dict], *, state: str,
           author_roster_id: int | None = None,
           weeks_played: int | None = None,
           baseline_weeks_played: int | None = None) -> list[dict]:
    """Choose what the page runs, from public items that already carry
    their score, band and horizon. Order and select; never re-score.

    The lead is the strongest item that may lead: at least Worth a line,
    about this week rather than a week the paper has already covered, and
    not the author's own roster. `featured` -- the Commissioner ticking the
    box when he adds an item to the issue -- chooses among those and only
    those: it cannot lift a stale or minor item into the lead, because the
    page would then be stating a significance the ranking does not hold.
    After the lead, one item per family in ranking order, up to MAX_ITEMS.
    """
    pool = sorted((i for i in items
                   if _allowed(i["kind"], state) and i["score"] >= SECONDARY_FLOOR
                   and _this_week(i, weeks_played, baseline_weeks_played)),
                  key=lambda i: -i["score"])

    def may_lead(i: dict) -> bool:
        return (i.get("horizon") != HISTORICAL and i["score"] >= LEAD_FLOOR
                and not _about_the_author(i, author_roster_id))

    candidates = [i for i in pool if may_lead(i)]
    lead = (next((i for i in candidates if i.get("featured")), None)
            or (candidates[0] if candidates else None))
    if lead is None:
        # No briefing without a lead. Running the tail under a Minor item
        # would present it as the most important thing that happened.
        return []
    chosen = [lead]
    kinds = {lead["kind"]}
    for i in pool:
        if len(chosen) >= MAX_ITEMS:
            break
        if i is lead or i["kind"] in kinds:
            continue
        if i["kind"] in _PROMOTIONAL_KINDS and _about_the_author(i, author_roster_id):
            continue
        chosen.append(i)
        kinds.add(i["kind"])
    return chosen


def _curation_lines(chosen: list[dict]) -> list[str]:
    """Why each item is on the page, in the ranking's own words. Kept on the
    model so a build can be read back against the inbox."""
    out = []
    for n, i in enumerate(chosen):
        out.append(f"{'lead' if n == 0 else 'also'}: {i['item_id']} · {i['band']} {i['score']}"
                   f" · {i.get('horizon') or 'current'}"
                   + (" · featured" if i.get("featured") else ""))
    return out


# --------------------------------------------------------------- assembly


def strongest_rooms(profile: dict, names: dict[int, str],
                    slugs: dict[int, str]) -> list[dict]:
    """Preseason replacement for a table of zeroes: who owns each skill
    position. K and DST are deliberately absent — a kicker room has never
    been the reason to click into a team page in August."""
    if not profile:
        return []
    rows = []
    for pos in profile["positions"]:
        if pos not in SKILL_POSITIONS:
            continue
        ranked = profile["ranks"][pos]
        rid = min(ranked, key=ranked.get)
        rows.append({"pos": pos, "name": names.get(rid, f"Roster {rid}"),
                     "slug": slugs.get(rid), "n": profile["n"]})
    return rows


def build(ctx: dict) -> dict:
    """The whole front-page model.

    `ctx` is the builder's already-computed material -- the public items
    from `public_stream`, the names, the positional profile -- and nothing
    is recomputed here. No storage access, which keeps this testable with
    plain dictionaries."""
    weeks_played = int(ctx.get("weeks_played") or 0)
    week = int(ctx.get("week") or 1)
    state = season_state(weeks_played, week, ctx.get("playoff_week_start"))

    items = curate(ctx.get("items") or [], state=state,
                   author_roster_id=ctx.get("author_roster_id"),
                   weeks_played=weeks_played,
                   baseline_weeks_played=ctx.get("baseline_weeks_played"))
    show_standings = weeks_played > 0
    return {
        "state": state,
        "state_label": STATE_LABELS[state],
        "freshness": freshness_line(state, weeks_played, week, ctx.get("last_sync"),
                                    ctx.get("in_progress_week")),
        # The briefing and its lead stand or fall together. Returning a
        # lead while suppressing the briefing left the page's own social
        # description quoting a story the page had decided not to run.
        "briefing": items if len(items) >= MIN_ITEMS else [],
        "lead": items[0] if len(items) >= MIN_ITEMS else None,
        "secondary": items[1:] if len(items) >= MIN_ITEMS else [],
        "curation": _curation_lines(items) if len(items) >= MIN_ITEMS else [],
        "show_standings": show_standings,
        "standings_note": (None if show_standings else
                           "Standings open once games are played; before then the "
                           "table is a row of zeroes and a random tiebreak."),
        "rooms": (strongest_rooms(ctx.get("profile"), ctx["names"], ctx["slugs"])
                  if not show_standings else []),
        # A static site cannot know who is reading it, so the closest thing to
        # "my team" is one click from the front page to every team page. The
        # alternative is a reader hunting through Teams for their own name,
        # which is the single most common thing anyone wants to do here.
        "teams": sorted(({"name": nm, "slug": ctx["slugs"].get(rid)}
                         for rid, nm in ctx["names"].items()
                         if ctx["slugs"].get(rid)),
                        key=lambda t: t["name"].lower()),
        "weeks_played": weeks_played,
    }
