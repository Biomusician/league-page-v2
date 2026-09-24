"""One ranking, and a sense of what week it is.

Two things were wrong at once and they compounded.

The Change Inbox and the Command Brief each decided for themselves what the
week was about. The Inbox scored with `significance`; the Brief carried five
hand-rolled integer formulas over signals the Inbox had never seen. Measured
on the live data the two disagreed materially -- the Brief's top story sat
at Inbox rank 3 on Disco and rank 12 on The Surfeit -- and the Brief's
ranking is the one that wins, because it is what reaches the Lowdown's
PREP.md and therefore what a Claude Code authoring session reads.

And neither of them knew what week it was. The Surfeit's week-2 queue led
with a week-1 upset at the ceiling of 100: a game played a fortnight
earlier, written about, and shipped.

The fix for the second is deliberately not an age decay. A prior-week event
with something still live attached to it keeps its whole score; what the
penalty answers is "has the paper already said this".
"""
from __future__ import annotations

from leaguepage import significance
from leaguepage.significance import CURRENT, HISTORICAL, RECENT, horizon_of


def item(**over):
    base = {"item_id": "change:upset:1:3", "category": "result",
            "headline": "Upset", "magnitude": 0.8, "week": 1}
    base.update(over)
    return base


def ctx(**over):
    base = {"current_week": 2, "covered_weeks": {1}}
    base.update(over)
    return base


# ------------------------------------------------------------------ horizon

def test_this_weeks_event_is_current():
    assert horizon_of(item(week=2), ctx())[0] == CURRENT


def test_an_event_with_no_week_is_about_now():
    """Standings, playoff odds, roster construction: these describe the
    league as it stands, so there is no earlier week to discount."""
    assert horizon_of(item(week=None), ctx())[0] == CURRENT
    assert horizon_of({"item_id": "signal:construction:4"}, ctx())[0] == CURRENT


def test_a_covered_week_is_historical_and_says_which_issue_covered_it():
    horizon, why = horizon_of(item(week=1), ctx())
    assert horizon == HISTORICAL
    assert "week 1 issue" in why


def test_an_uncovered_earlier_week_is_recent_not_historical():
    """A week the paper has not written about yet is still live editorial
    material, however old the games are. The week closes when the issue
    ships, not when the games end."""
    assert horizon_of(item(week=1), ctx(covered_weeks=set()))[0] == RECENT


def test_a_live_consequence_keeps_an_old_event_current():
    """The case the brief names: a player added last week who is starting
    now. It outranks nothing by being old -- it is current because something
    about it is happening this week, and the item has to say what."""
    horizon, why = horizon_of(
        item(week=1, live_consequence="Drew Lock is in this week's starting lineup"),
        ctx())
    assert horizon == CURRENT
    assert "starting lineup" in why


def test_the_horizon_travels_with_the_score():
    assert significance.score_item(item(week=2), ctx())["horizon"] == CURRENT
    assert significance.score_item(item(week=1), ctx())["horizon"] == HISTORICAL


# ----------------------------------------------------------------- the score

def test_a_covered_week_is_demoted_and_not_deleted():
    """The Surfeit's week-2 queue led with a week-1 upset at 100. It should
    drop below the current week's business and still be visible: he may
    genuinely want to write a callback."""
    live = significance.score_item(item(week=2), ctx())["score"]
    old = significance.score_item(item(week=1), ctx())["score"]
    assert old < live, "a covered week does not outrank the current one"
    assert old > 0, "and it is not erased"


def test_the_penalty_says_so_in_words():
    comps = significance.score_item(item(week=1), ctx())["components"]
    hit = [c for c in comps if "already covered" in c["label"]]
    assert hit and hit[0]["points"] < 0
    assert "week 1 issue" in hit[0]["label"]


def test_a_live_consequence_is_worth_the_whole_score():
    """Not a partial discount. If it is current, it is current."""
    current = significance.score_item(item(week=2), ctx())["score"]
    revived = significance.score_item(
        item(week=1, live_consequence="his new quarterback starts today"), ctx())["score"]
    assert revived == current


def test_a_revived_item_states_its_consequence_on_the_page():
    comps = significance.score_item(
        item(week=1, live_consequence="his new quarterback starts today"),
        ctx())["components"]
    assert any("still live: his new quarterback starts today" == c["label"] for c in comps)


def test_freshness_is_not_awarded_to_a_fortnight_old_result():
    """`fresh` means "new since the last reviewed sync", which is a fact
    about the Commissioner's attention, not about the event. A stale
    baseline made every old result collect it."""
    comps = significance.score_item(item(week=1, fresh=True), ctx())["components"]
    assert not any("new since" in c["label"] for c in comps)
    comps2 = significance.score_item(item(week=2, fresh=True), ctx())["components"]
    assert any("new since" in c["label"] for c in comps2)


def test_without_a_current_week_nothing_is_discounted():
    """A caller that does not say what week it is gets the old behaviour
    rather than a silent demotion of everything."""
    assert significance.score_item(item(week=1), {})["horizon"] == CURRENT
    assert (significance.score_item(item(week=1), {})["score"]
            == significance.score_item(item(week=2), ctx())["score"])


# ------------------------------------------------------- one ranking, shared

def test_the_two_surfaces_read_the_same_scorer():
    """The structural claim. `command_brief` must not compute a score of its
    own: the five formulas it used to carry are gone, and what it renders
    comes out of the shared stream."""
    import inspect

    from leaguepage import command_brief

    src = inspect.getsource(command_brief)
    assert "_stories_from_stream" in src
    for gone in ("def _story(", "def _construction(", "def _move_stories(",
                 "def _injured_starters("):
        assert gone not in src, f"{gone} is a second opinion about importance"


def test_the_brief_scores_are_significance_scores(monkeypatch):
    """Every story the Brief shows carries the score the shared stream gave
    it, not one this page computed."""
    from leaguepage import command_brief

    stream = [
        {"item_id": "signal:construction:1", "headline": "A", "teams": [],
         "significance": {"score": 71, "horizon": CURRENT}, "decision": None},
        {"item_id": "change:upset:2:1", "headline": "B", "teams": [],
         "significance": {"score": 44, "horizon": CURRENT}, "decision": None},
    ]
    import leaguepage.change_inbox as ci

    monkeypatch.setattr(ci, "build_inbox", lambda *a, **k: {"items": stream})
    out = command_brief._stories_from_stream(None, None, "2026", 2)
    assert [s["score"] for s in out] == [71, 44]
    assert [s["kind"] for s in out] == ["construction", "result"]


def test_an_item_the_commissioner_ignored_is_not_a_story():
    from leaguepage import command_brief
    import leaguepage.change_inbox as ci

    stream = [{"item_id": "change:upset:2:1", "headline": "B", "teams": [],
               "significance": {"score": 90}, "decision": "ignore"},
              {"item_id": "change:upset:2:2", "headline": "C", "teams": [],
               "significance": {"score": 10}, "decision": None}]
    real = ci.build_inbox
    try:
        ci.build_inbox = lambda *a, **k: {"items": stream}
        out = command_brief._stories_from_stream(None, None, "2026", 2)
    finally:
        ci.build_inbox = real
    assert [s["headline"] for s in out] == ["C"]
