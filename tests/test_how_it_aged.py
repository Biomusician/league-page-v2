"""The longitudinal half of the transaction ledger.

The at-the-time rationale is never rewritten. This answers a different
question, later: did the thing he was reaching for actually arrive?
"""
from __future__ import annotations

from leaguepage.config import get_league
from leaguepage.transaction_analysis import aged_line, how_it_aged

from fixtures import add_players, populate_league, populate_matchups

DISCO = get_league("disco")
SEASON = "2027"


def _env(storage):
    populate_league(storage, DISCO, teams=12, season=SEASON)
    add_players(storage, {"added": ("New Back", "RB", 40),
                          "cut": ("Old Back", "RB", 90)})
    return {"txn_id": "t1", "week": 1, "type": "waiver", "rids": [3],
            "adds": [{"pid": "added", "rid": 3, "name": "New Back", "pos": "RB"}],
            "drops": [{"pid": "cut", "rid": 3, "name": "Old Back", "pos": "RB"}]}


def _week(storage, wk, *, points, starters):
    populate_matchups(storage, DISCO, week=wk, teams=12,
                      scores={rid: 100.0 + rid for rid in range(1, 13)},
                      players_points=points, starters=starters)


def test_nothing_is_claimed_before_a_week_has_passed(storage):
    row = _env(storage)
    assert how_it_aged(storage, DISCO, row, through_week=1) is None


def test_the_added_player_is_read_on_the_roster_that_added_him(storage):
    row = _env(storage)
    for wk in (2, 3, 4):
        _week(storage, wk, points={3: {"added": 14.0}}, starters={3: ["added"]})
    aged = how_it_aged(storage, DISCO, row, through_week=4)
    assert aged["added"][0]["starts"] == 3
    assert aged["added"][0]["points"] == 42.0
    assert "started 3 of 3 weeks since, for 42 points" in aged_line(aged)


def test_the_dropped_player_is_followed_wherever_he_went(storage):
    """The interesting question about a drop is what he did next, and for
    whom. Only the add side was ever read."""
    row = _env(storage)
    for wk in (2, 3):
        _week(storage, wk, points={3: {"added": 2.0}, 7: {"cut": 20.0}},
              starters={3: [], 7: ["cut"]})
    names = {7: "Corn-Fed Fatties"}
    aged = how_it_aged(storage, DISCO, row, through_week=3, names=names)
    dropped = aged["dropped"][0]
    assert dropped["points"] == 40.0
    assert dropped["claimed_by"] == "Corn-Fed Fatties"
    assert "Old Back has scored 40 for Corn-Fed Fatties" in aged_line(aged)


def test_a_player_nobody_rostered_is_not_reported(storage):
    row = _env(storage)
    for wk in (2, 3):
        _week(storage, wk, points={3: {"added": 8.0}}, starters={3: ["added"]})
    aged = how_it_aged(storage, DISCO, row, through_week=3)
    assert aged["dropped"] == []


def test_the_room_it_was_aimed_at_is_checked(storage):
    """Nothing re-read the positional room afterwards, so 'did the weakness
    get solved' was never answered."""
    row = _env(storage)
    for wk in (2, 3):
        _week(storage, wk, points={3: {"added": 9.0}}, starters={3: ["added"]})
    profile = {"ranks": {"RB": {3: 4}}}
    context = {"adds": {"added": {"pos": "RB", "before": 12, "after": 12}}}
    aged = how_it_aged(storage, DISCO, row, through_week=3,
                       profile=profile, context=context)
    assert aged["room"] == {"position": "RB", "before": 12, "now": 4, "solved": True}
    assert "the RB room went #12 to #4" in aged_line(aged)


def test_a_room_that_did_not_move_says_so(storage):
    row = _env(storage)
    for wk in (2, 3):
        _week(storage, wk, points={3: {"added": 1.0}}, starters={3: []})
    profile = {"ranks": {"RB": {3: 12}}}
    context = {"adds": {"added": {"pos": "RB", "before": 12, "after": 12}}}
    aged = how_it_aged(storage, DISCO, row, through_week=3,
                       profile=profile, context=context)
    assert aged["room"]["solved"] is False
    # The data says so; the page does not. "The TE room is still #7" ran
    # seven times down Disco's Force Flow as the only thing eleven moves
    # had to report, which is filler, so a room that did not move and a
    # player who has not started make no line at all.
    assert aged_line(aged) == ""


def test_the_drop_week_game_belongs_to_the_team_that_let_him_go(storage):
    """Sleeper files the post-game waiver run in the week just played, so
    the drop week holds the player's last game for the dropping team. The
    live page credited 12.82 of those points to the team that claimed him
    ("scored 21.8 for" a team he had scored 9.02 for)."""
    row = _env(storage)
    _week(storage, 1, points={3: {"cut": 12.82}}, starters={3: ["cut"]})
    _week(storage, 2, points={7: {"cut": 9.02}}, starters={7: ["cut"]})
    aged = how_it_aged(storage, DISCO, row, through_week=2,
                       names={7: "Corn-Fed Fatties"})
    dropped = aged["dropped"][0]
    assert dropped["points"] == 9.02
    assert dropped["claimed_by"] == "Corn-Fed Fatties"


def test_bench_points_are_nobodys_points(storage):
    row = _env(storage)
    _week(storage, 2, points={7: {"cut": 30.0}}, starters={7: []})
    _week(storage, 3, points={7: {"cut": 20.0}}, starters={7: ["cut"]})
    aged = how_it_aged(storage, DISCO, row, through_week=3,
                       names={7: "Corn-Fed Fatties"})
    assert aged["dropped"][0]["points"] == 20.0
    assert "Old Back has scored 20 for Corn-Fed Fatties" in aged_line(aged)


def test_points_for_two_teams_are_not_credited_to_one(storage):
    row = _env(storage)
    _week(storage, 2, points={7: {"cut": 10.0}}, starters={7: ["cut"]})
    _week(storage, 3, points={9: {"cut": 11.0}}, starters={9: ["cut"]})
    aged = how_it_aged(storage, DISCO, row, through_week=3,
                       names={7: "Corn-Fed Fatties", 9: "The Dude"})
    assert aged["dropped"][0]["claimed_by"] is None
    assert "Old Back has scored 21 elsewhere" in aged_line(aged)


def test_a_bracketed_stage_name_is_the_same_stage(storage):
    """August contexts spell the stage "preseason (consensus ranks)"; the
    profile spells it without brackets. The comparison dropped every room
    line as a stage change it was not."""
    row = _env(storage)
    _week(storage, 2, points={3: {"added": 9.0}}, starters={3: ["added"]})
    profile = {"stage": "preseason consensus ranks", "ranks": {"RB": {3: 4}}}
    context = {"stage": "preseason (consensus ranks)",
               "adds": {"added": {"pos": "RB", "before": 12, "after": 12}}}
    aged = how_it_aged(storage, DISCO, row, through_week=2,
                       profile=profile, context=context)
    assert aged["room"]["now"] == 4
    other = dict(profile, stage="in-season blend")
    aged = how_it_aged(storage, DISCO, row, through_week=2,
                       profile=other, context=context)
    assert aged["room"] is None


def test_a_drop_filed_before_the_add_in_the_same_leg_is_not_a_second_thought(storage):
    """Sleeper's leg holds a whole waiver run. A drop of the same player
    that settled before the add is the old stint ending, and read as
    "dropped again" it contradicted the move it was describing."""
    row = dict(_env(storage), settled=5000)
    storage.save_transactions(DISCO.league_id, 1, [
        {"transaction_id": "early", "type": "free_agent", "status": "complete",
         "adds": None, "drops": {"added": 3}, "roster_ids": [3], "leg": 1,
         "status_updated": 4000, "created": 3990, "settings": {}, "metadata": None},
    ])
    _week(storage, 2, points={3: {"added": 12.0}}, starters={3: ["added"]})
    aged = how_it_aged(storage, DISCO, row, through_week=2)
    assert aged["added"][0]["dropped_after"] is None
    storage.save_transactions(DISCO.league_id, 2, [
        {"transaction_id": "late", "type": "free_agent", "status": "complete",
         "adds": None, "drops": {"added": 3}, "roster_ids": [3], "leg": 2,
         "status_updated": 9000, "created": 8990, "settings": {}, "metadata": None},
    ])
    aged = how_it_aged(storage, DISCO, row, through_week=2)
    assert aged["added"][0]["dropped_after"]["week"] == 2
