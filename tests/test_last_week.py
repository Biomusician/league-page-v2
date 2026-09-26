"""The Last Week block: the finished game, the week against the league,
and the one swap that would have changed the result.

On a league that plays a median game the swap can flip either half of the
week. The median is recomputed with the swap applied, because the team's
own score is one of the twelve it is measured against; and a player on IR
is not a bench the manager could have started.
"""
from __future__ import annotations

from leaguepage import last_week
from leaguepage.config import League

from fixtures import add_players, populate_league, populate_matchups

LG = League(slug="disco", display_name="DISCO CHAT", league_id="LW1", theme="disco",
            subtitle="t", adp_source="")
SLOTS = ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX"]


def _league(storage, *, median: bool):
    populate_league(storage, LG, teams=12, season="2027", median_game=median)
    add_players(storage, {"qb1": ("Starter Quarterback", "QB", 10),
                          "qb2": ("Bench Quarterback", "QB", 20),
                          "ir1": ("Reserve Runner", "RB", 30)})
    rosters = storage.get_rosters(LG.league_id)
    for r in rosters:
        if r["roster_id"] == 1:
            r["reserve"] = ["ir1"]
    storage.save_rosters(LG.league_id, rosters)


def _week(storage, scores, *, points, starters):
    populate_matchups(storage, LG, week=1, teams=12, scores=scores,
                      players_points=points, starters=starters)
    storage.set_meta("current_week", "2")


NAMES = {rid: f"Team {rid}" for rid in range(1, 13)}
SLUGS = {rid: f"team-{rid}" for rid in range(1, 13)}


def test_the_week_against_the_league_is_counted(storage):
    _league(storage, median=False)
    scores = {rid: 100.0 + rid for rid in range(1, 13)}
    _week(storage, scores, points={}, starters={})
    out = last_week.build(storage, LG, 2, NAMES, SLUGS, slots=SLOTS)
    assert out[12]["outscored"] == 11 and out[12]["field"] == 11
    assert out[1]["outscored"] == 0


def test_a_swap_that_beats_the_recomputed_median_says_so_on_a_median_league(storage):
    """Team 1 won the game (101 v 100 from a bench-less opponent) but lost
    the median. A +40 swap puts it above the median of the twelve scores
    with the new score in the set, so the line says so and never claims
    the game, which it already won."""
    _league(storage, median=True)
    scores = {1: 101.0, 2: 100.0}
    scores.update({rid: 120.0 + rid for rid in range(3, 13)})
    _week(storage, scores, points={1: {"qb1": 5.0, "qb2": 45.0}}, starters={1: ["qb1"]})
    out = last_week.build(storage, LG, 2, NAMES, SLUGS, slots=SLOTS)
    assert out[1]["result"] == "W"
    assert "lost the median" in " ".join(out[1]["context"])
    assert out[1]["bench"].endswith("by 40, which would have beaten the median")


def test_a_swap_too_small_to_clear_the_new_median_claims_nothing(storage):
    _league(storage, median=True)
    scores = {1: 101.0, 2: 100.0}
    scores.update({rid: 120.0 + rid for rid in range(3, 13)})
    _week(storage, scores, points={1: {"qb1": 5.0, "qb2": 15.0}}, starters={1: ["qb1"]})
    out = last_week.build(storage, LG, 2, NAMES, SLUGS, slots=SLOTS)
    assert out[1]["bench"] == "Bench Quarterback on the bench outscored Starter Quarterback by 10"


def test_a_player_on_reserve_is_not_a_bench(storage):
    _league(storage, median=False)
    scores = {1: 90.0, 2: 100.0}
    scores.update({rid: 110.0 + rid for rid in range(3, 13)})
    _week(storage, scores, points={1: {"qb1": 5.0, "ir1": 30.0}}, starters={1: ["qb1"]})
    out = last_week.build(storage, LG, 2, NAMES, SLUGS, slots=SLOTS)
    assert out[1]["bench"] is None


def test_the_median_clause_agrees_with_the_game(storage):
    """A loss above the median read "beat the median too", a second win
    after a loss the card had just printed."""
    _league(storage, median=True)
    scores = {rid: 100.0 + rid for rid in range(1, 13)}
    scores[11], scores[12] = 111.5, 112.25    # 11 loses to 12, both above the median
    populate_matchups(storage, LG, week=1, teams=12, scores=scores,
                      pairs=[(1, 2), (3, 4), (5, 6), (7, 8), (9, 10), (11, 12)])
    storage.set_meta("current_week", "2")
    out = last_week.build(storage, LG, 2, NAMES, SLUGS, slots=SLOTS)
    assert "but beat the median" in " ".join(out[11]["context"])
    assert "beat the median too" in " ".join(out[12]["context"])
    assert "lost the median too" in " ".join(out[1]["context"])
    assert out[11]["score"] == "111.50 – 112.25"
