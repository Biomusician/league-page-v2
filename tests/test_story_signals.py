"""The signal producers: one definition of "built lopsided", and the three
families the front page used to score for itself, emitted in the shape the
one ranker reads.
"""
from __future__ import annotations

from leaguepage import story_signals as ss

NAMES = {1: "Alpha", 2: "Bravo", 3: "Charlie", 4: "Delta", 5: "Echo", 6: "Foxtrot"}


def profile(ranks, *, rated=None, n=6):
    return {"n": n, "stage": "reference-ranks", "positions": list(ranks),
            "ranks": ranks, "rated": rated, "teams": {rid: {} for rid in NAMES}}


def flat(value):
    return {rid: value for rid in NAMES}


# ------------------------------------------------------- lopsided rooms

def test_a_top_room_beside_a_bottom_room_is_lopsided():
    p = profile({"QB": {**flat(3), 1: 1}, "RB": {**flat(3), 1: 6}, "WR": flat(3),
                 "TE": flat(3), "K": {**flat(3), 1: 6}})
    shape = ss.lopsided_rooms(p, 1)
    assert shape == {"top_pos": "QB", "top_rank": 1, "bot_pos": "RB", "bot_rank": 6,
                     "gap": 5, "n": 6, "superflex_hole": False}


def test_a_balanced_roster_is_not():
    p = profile({"QB": {**flat(3), 1: 2}, "RB": {**flat(3), 1: 4}, "WR": flat(3)})
    assert ss.lopsided_rooms(p, 1) is None
    # a kicker room never counts on either side of the ledger
    k = profile({"QB": {**flat(3), 1: 1}, "K": {**flat(3), 1: 6}, "RB": flat(3)})
    assert ss.lopsided_rooms(k, 1) is None


def test_the_best_and_the_worst_room_name_the_spread():
    """Two top rooms and two bottom rooms: the whole spread is the story,
    so the item names #1 and #6, not whichever came first in the dict."""
    p = profile({"RB": {**flat(3), 1: 2}, "QB": {**flat(3), 1: 1},
                 "TE": {**flat(3), 1: 5}, "WR": {**flat(3), 1: 6}})
    shape = ss.lopsided_rooms(p, 1)
    assert (shape["top_pos"], shape["bot_pos"], shape["gap"]) == ("QB", "WR", 5)


def test_a_superflex_qb_hole_is_the_league_specific_twist():
    p = profile({"QB": {**flat(3), 1: 6}, "RB": {**flat(3), 1: 1}, "WR": flat(3)})
    assert ss.lopsided_rooms(p, 1, superflex=True)["superflex_hole"] is True
    assert ss.lopsided_rooms(p, 1, superflex=False)["superflex_hole"] is False
    items = ss.construction_items(p, NAMES, superflex=True)
    assert [i["roster_ids"] for i in items] == [[1]]
    assert items[0]["consequence"] == 0.6 and "second starting slot" in items[0]["what_changed"]


def test_an_unrated_room_cannot_be_either_side():
    """A rank with no score behind it is a placeholder, not a verdict."""
    ranks = {"QB": {**flat(3), 1: 1}, "RB": {**flat(3), 1: 6}, "WR": flat(3)}
    every = {"QB": set(NAMES), "RB": set(NAMES), "WR": set(NAMES)}
    assert ss.lopsided_rooms(profile(ranks, rated=every), 1)
    unrated_rb = {**every, "RB": set(NAMES) - {1}}
    assert ss.lopsided_rooms(profile(ranks, rated=unrated_rb), 1) is None


def test_construction_items_read_the_one_definition(monkeypatch):
    seen = []

    def spy(profile, rid, *, superflex=False):
        seen.append(rid)
        return None

    monkeypatch.setattr(ss, "lopsided_rooms", spy)
    assert ss.construction_items(profile({"QB": flat(3)}), NAMES, superflex=False) == []
    assert seen == list(NAMES)


# ---------------------------------------------------------------- form

def test_form_names_the_hot_and_the_cold():
    form = {rid: {"rank": rid, "window": 3, "window_label": "3 weeks", "avg": 100 - rid}
            for rid in NAMES}
    items = {i["item_id"]: i for i in ss.form_items(form, NAMES)}
    assert set(items) == {"signal:form:1", "signal:form:2", "signal:form:5", "signal:form:6"}
    assert items["signal:form:1"]["direction"] == "hot"
    assert items["signal:form:1"]["magnitude"] == 1.0
    assert "3 weeks" in items["signal:form:1"]["headline"]
    assert items["signal:form:6"]["direction"] == "trouble"
    assert items["signal:form:6"]["magnitude"] == 1.0
    assert items["signal:form:2"]["roster_ids"] == [2]
    assert all(i.get("week") is None for i in items.values()), "the state of the league now"
    assert ss.form_items(None, NAMES) == []


# ------------------------------------------------------------- cutline

def test_the_cutline_is_the_last_seed_against_the_first_team_out():
    outlook = {"stage": "percentages", "playoff_teams": 2,
               "teams": {1: {"odds": 0.9}, 2: {"odds": 0.55}, 3: {"odds": 0.5},
                         4: {"odds": 0.05}}}
    it = ss.cutline_item(outlook, NAMES)
    assert it["item_id"] == "signal:cutline"
    assert it["roster_ids"] == [2, 3] and it["teams"] == ["Bravo", "Charlie"]
    assert "55% against 50%" in it["what_changed"]
    assert abs(it["magnitude"] - 0.95) < 1e-9 and it["consequence"] == 1.0


def test_the_cutline_is_silent_when_there_is_nothing_to_say():
    assert ss.cutline_item({"stage": "too_early", "playoff_teams": 2}, NAMES) is None
    assert ss.cutline_item({"playoff_teams": 4, "teams": {1: {"odds": 1}, 2: {"odds": 1}}},
                           NAMES) is None
    assert ss.cutline_item(None, NAMES) is None


# --------------------------------------------------------------- draft

def _analysis(picks):
    return {"picks": picks, "total_teams": 6, "adp_source": "test-board",
            "teams": [{"team_slug": "alpha", "roster_id": 1},
                      {"team_slug": "bravo", "roster_id": 2}]}


def pick(no, name, delta, team="alpha", pos="RB", **extra):
    return {"pick_no": no, "name": name, "delta": delta, "adp": no - delta,
            "position": pos, "team_slug": team, "off_board": False, **extra}


def test_the_boldest_call_and_the_best_value():
    picks = [pick(3, "Reach Guy", -30), pick(9, "Small Reach", -6, team="bravo"),
             pick(40, "Value Guy", 24, team="bravo"), pick(50, "Kicker", -40, pos="K")]
    items = ss.draft_items(_analysis(picks), NAMES, weeks_played=0)
    assert [i["item_id"] for i in items] == ["signal:draft:reach:3", "signal:draft:steal:40"]
    reach, steal = items
    assert reach["headline"] == "Alpha took Reach Guy" and reach["roster_ids"] == [1]
    assert steal["headline"] == "Bravo got Value Guy" and steal["roster_ids"] == [2]
    assert reach["magnitude"] == 1.0, "30 picks in a 6-team draft: past the scale, clamped"
    assert steal["magnitude"] == 1.0
    assert "consensus board" in reach["what_changed"]
    assert all(i.get("week") is None for i in items)


def test_draft_material_stops_once_the_opening_weeks_are_over():
    picks = [pick(3, "Reach Guy", -30)]
    assert ss.draft_items(_analysis(picks), NAMES, weeks_played=2)
    assert ss.draft_items(_analysis(picks), NAMES, weeks_played=3) == []
    assert ss.draft_items(None, NAMES, weeks_played=0) == []
