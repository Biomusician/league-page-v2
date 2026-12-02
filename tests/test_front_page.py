"""Front page: season-state adaptation, and curation of the one ranking.

Two bugs this file exists to prevent. The one that shipped: a homepage
whose second module was a table of 0-0 / 0.0 PF in August. And the one
that replaced it: a front page running seven scorers of its own beside the
Change Inbox's ranking, so that the paper's own triage and its public lead
disagreed on both leagues. The front page curates now; it never re-scores.
"""
from __future__ import annotations

import pytest

from leaguepage import front_page as fp
from leaguepage.significance import HISTORICAL

NAMES = {1: "Statistical Anomalies", 2: "Los Bandidos", 3: "Wild SeeKats",
         4: "Dave", 5: "Gary"}
SLUGS = {rid: f"team-{rid}" for rid in NAMES}


def profile(n=5, ranks=None):
    positions = ["QB", "RB", "WR", "TE", "K", "DEF"]
    ranks = ranks or {p: {rid: ((rid + i) % n) + 1 for rid in NAMES}
                      for i, p in enumerate(positions)}
    return {"n": n, "positions": positions, "ranks": ranks,
            "teams": {rid: {} for rid in NAMES}}


def band(score):
    return ("Lead story" if score >= 80 else "Strong" if score >= 60
            else "Worth a line" if score >= 40 else "Minor")


def item(kind, score, *, item_id=None, horizon="current", featured=False,
         roster_ids=(), week=None):
    """A public item as `public_stream` hands it over: scored already."""
    return {"item_id": item_id or f"x:{kind}:{score}", "kind": kind,
            "label": kind.title(), "headline": f"{kind} at {score}", "detail": "why",
            "href": "standings/index.html", "cta": "More", "tags": [],
            "score": score, "band": band(score), "horizon": horizon,
            "featured": featured, "roster_ids": list(roster_ids), "week": week}


def ctx(**over):
    base = {
        "week": 1, "weeks_played": 0, "playoff_week_start": 15,
        "last_sync": "2026-08-30T23:01:08-04:00",
        "names": NAMES, "slugs": SLUGS, "profile": profile(), "items": [],
    }
    base.update(over)
    return base


def kinds(front):
    return [i["kind"] for i in front["briefing"]]


OPENING = dict(weeks_played=1, week=2)
MIDSEASON = dict(weeks_played=6, week=7)
RACE = dict(weeks_played=11, week=12)


# ------------------------------------------------------------ season state

@pytest.mark.parametrize("played,week,expected", [
    (0, 1, fp.PRESEASON),
    (0, 6, fp.PRESEASON),        # the counter moved; no games did
    (1, 2, fp.OPENING),
    (2, 3, fp.OPENING),
    (4, 5, fp.MIDSEASON),
    (10, 11, fp.PLAYOFF_RACE),
    (13, 15, fp.POSTSEASON),
])
def test_season_state(played, week, expected):
    assert fp.season_state(played, week, 15) == expected


def test_freshness_tells_a_visitor_what_the_site_knows():
    assert "no games played" in fp.freshness_line(fp.PRESEASON, 0, 1, None)
    assert fp.freshness_line(fp.MIDSEASON, 4, 5, None) == "Complete through Week 4"
    assert "synced 2026-08-30" in fp.freshness_line(fp.MIDSEASON, 4, 5,
                                                    "2026-08-30T23:01:08-04:00")


def test_freshness_names_a_week_that_is_still_being_played():
    line = fp.freshness_line(fp.MIDSEASON, 4, 5, None, in_progress_week=5)
    assert line == "Complete through Week 4 · Week 5 in progress"
    assert "in progress" not in fp.freshness_line(fp.MIDSEASON, 4, 5, None)


# ------------------------------------------------------------- preseason

def test_preseason_suppresses_the_zero_zero_table():
    front = fp.build(ctx())
    assert front["show_standings"] is False
    assert front["standings_note"]
    assert front["rooms"], "preseason needs something in the standings slot"


def test_preseason_rooms_are_skill_positions_only():
    front = fp.build(ctx())
    assert [r["pos"] for r in front["rooms"]] == ["QB", "RB", "WR", "TE"]


def test_standings_appear_once_games_exist():
    front = fp.build(ctx(**MIDSEASON))
    assert front["show_standings"] is True
    assert front["rooms"] == []
    assert front["freshness"] == "Complete through Week 6 · synced 2026-08-30"


# -------------------------------------------------------------- curation

def test_the_lead_is_the_rankings_top_eligible_item():
    """No weights of its own: the order the inbox ranked is the order the
    page runs, and the model says so in its own words."""
    front = fp.build(ctx(**OPENING, items=[item("watch", 55), item("move", 48),
                                           item("draft", 44)]))
    assert kinds(front) == ["watch", "move", "draft"]
    assert front["lead"]["kind"] == "watch"
    assert front["curation"][0].startswith("lead: x:watch:55 · Worth a line 55")


def test_nothing_below_worth_a_line_leads():
    """Minor items may never be the most important thing that happened;
    with no lead there is no briefing, whatever else is in the pool."""
    front = fp.build(ctx(**OPENING, items=[item("watch", 36), item("move", 30)]))
    assert front["briefing"] == [] and front["lead"] is None


def test_a_covered_week_never_leads_but_may_ride_along():
    """The upset the paper already wrote about is still true and still the
    biggest number on the board. It is context now, under this week's lead."""
    front = fp.build(ctx(**MIDSEASON, items=[
        item("upset", 90, horizon=HISTORICAL, week=1), item("watch", 44), item("move", 30)]))
    assert front["lead"]["kind"] == "watch"
    assert kinds(front) == ["watch", "upset", "move"]


def test_a_stale_baseline_does_not_run_as_this_week():
    """Ten weeks unpublished: the baseline is week 1, the season is through
    week 12. A leader change since September and a week-10 blowout went
    under "Also this week". Only what is about week 12 may run."""
    stale = dict(weeks_played=12, week=12, baseline_weeks_played=1)
    items = [item("leader", 90), item("upset", 88, week=12),
             item("blowout", 85, week=10), item("blowout", 70, week=12, item_id="now"),
             item("watch", 60), item("move", 45, week=12)]
    front = fp.build(ctx(**stale, items=items))
    assert front["lead"]["item_id"] == "now"
    assert kinds(front) == ["blowout", "watch", "move"]


def test_a_baseline_one_week_old_runs_as_before():
    fresh = dict(weeks_played=12, week=12, baseline_weeks_played=11)
    front = fp.build(ctx(**fresh, items=[item("leader", 90), item("upset", 88, week=12),
                                         item("watch", 60)]))
    assert kinds(front) == ["leader", "upset", "watch"]


def test_an_uncovered_older_week_is_not_this_week_but_a_covered_one_rides_along():
    items = [item("watch", 60), item("blowout", 85, week=9),
             item("upset", 80, week=9, horizon=HISTORICAL)]
    front = fp.build(ctx(weeks_played=12, week=12, items=items))
    assert kinds(front) == ["watch", "upset"]


def test_featured_chooses_among_eligible_leads_only():
    """The Commissioner's box picks the lead from what may lead. It cannot
    make a Minor item or a covered week the most important event."""
    eligible = [item("watch", 70), item("move", 45, featured=True)]
    assert fp.build(ctx(**OPENING, items=eligible))["lead"]["kind"] == "move"
    assert "featured" in fp.build(ctx(**OPENING, items=eligible))["curation"][0]

    minor = [item("watch", 70), item("move", 30, featured=True)]
    front = fp.build(ctx(**OPENING, items=minor))
    assert front["lead"]["kind"] == "watch" and "move" in kinds(front)

    stale = [item("watch", 70), item("upset", 95, horizon=HISTORICAL, featured=True)]
    assert fp.build(ctx(**MIDSEASON, items=stale))["lead"]["kind"] == "watch"


def test_one_item_per_family():
    front = fp.build(ctx(**OPENING, items=[
        item("watch", 60, item_id="a"), item("watch", 55, item_id="b"), item("move", 41)]))
    assert kinds(front) == ["watch", "move"]
    assert front["lead"]["item_id"] == "a"


def test_the_author_never_leads_and_never_takes_a_promotional_slot():
    """His own roster is the top item on the live data in both leagues. It
    does not headline his own newsletter, and it is not the Team to Watch
    or Running Hot; a move he made is still news and may ride along."""
    front = fp.build(ctx(**OPENING, author_roster_id=1, items=[
        item("watch", 60, item_id="me", roster_ids=[1]),
        item("watch", 50, item_id="them", roster_ids=[3]),
        item("form", 45, roster_ids=[1]),
        item("value", 44, roster_ids=[1]),     # nor Best Value on his own page
        item("draft", 43, roster_ids=[1]),     # nor the Boldest Call
        item("move", 42, roster_ids=[1])]))
    assert front["lead"]["item_id"] == "them"
    assert kinds(front) == ["watch", "move"]


def test_a_game_the_author_played_is_not_his_alone():
    front = fp.build(ctx(**MIDSEASON, author_roster_id=1, items=[
        item("upset", 70, roster_ids=[1, 4]), item("move", 42, roster_ids=[2])]))
    assert front["lead"]["kind"] == "upset"


def test_draft_material_is_preseason_furniture():
    items = [item("draft", 80), item("standings", 50), item("move", 41)]
    assert fp.build(ctx(**OPENING, items=items))["lead"]["kind"] == "draft"
    front = fp.build(ctx(**MIDSEASON, items=items))
    assert "draft" not in kinds(front) and front["lead"]["kind"] == "standings"


def test_the_cutline_waits_for_the_race():
    items = [item("cutline", 94), item("watch", 50), item("move", 41)]
    assert "cutline" not in kinds(fp.build(ctx(**MIDSEASON, items=items)))
    assert fp.build(ctx(**RACE, items=items))["lead"]["kind"] == "cutline"


def test_results_do_not_show_before_a_game_is_played():
    front = fp.build(ctx(items=[item("standings", 80), item("watch", 50), item("draft", 45)]))
    assert kinds(front) == ["watch", "draft"]


def test_briefing_is_suppressed_rather_than_padded():
    assert fp.build(ctx(**OPENING, items=[item("watch", 60)]))["briefing"] == []
    # the long tail the inbox collapses does not fill the page either
    front = fp.build(ctx(**OPENING, items=[item("watch", 60), item("move", 10)]))
    assert front["briefing"] == [] and front["lead"] is None
    assert fp.build(ctx(profile=None))["briefing"] == []


def test_item_count_is_capped():
    front = fp.build(ctx(**MIDSEASON, items=[
        item(k, 90 - i) for i, k in enumerate(["upset", "move", "watch", "form", "room"])]))
    assert len(front["briefing"]) == fp.MAX_ITEMS
    assert len(set(kinds(front))) == len(kinds(front)), "one item per kind"


def test_every_item_leads_somewhere():
    front = fp.build(ctx(**MIDSEASON, items=[item("watch", 60), item("move", 45)]))
    for i in front["briefing"]:
        assert i["href"] and not i["href"].startswith("/")
        assert i["cta"]


def test_the_lead_and_the_briefing_stand_or_fall_together():
    front = fp.build(ctx(**OPENING, items=[item("watch", 60)]))
    assert front["lead"] is None and front["secondary"] == [] and front["curation"] == []
