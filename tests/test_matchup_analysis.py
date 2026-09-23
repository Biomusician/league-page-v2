from __future__ import annotations

from leaguepage.matchup_analysis import (COMPLETE, IN_PROGRESS, UNPLAYED, analyze_week,
                                         derived_records,
                                         optimal_points, week_states, weekly_scores)

from fixtures import TEST_LEAGUE, populate_league, populate_matchups, set_records


def test_ten_team_week_pairs_five_matchups(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10)
    a = analyze_week(storage, TEST_LEAGUE, 1)
    assert len(a["matchups"]) == 5
    assert a["total_teams"] == 10


def test_twelve_team_week_pairs_six_matchups(storage):
    populate_league(storage, teams=12, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=12)
    a = analyze_week(storage, TEST_LEAGUE, 1)
    assert len(a["matchups"]) == 6


def test_no_matchup_data_returns_none(storage):
    populate_league(storage, teams=10, rounds=3, picks="none")
    assert analyze_week(storage, TEST_LEAGUE, 1) is None


def test_projection_unavailable_is_declared_not_fabricated(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10)
    a = analyze_week(storage, TEST_LEAGUE, 1)
    m = a["matchups"][0]
    assert m["projection"]["a"] is None and m["projection"]["margin"] is None
    assert any("projected_score" in u for u in m["unavailable"])
    assert any("games not yet played" in u for u in m["unavailable"])


def test_co_managed_team_appears_in_matchup(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete", co_managed_roster=1)
    populate_matchups(storage, week=1, teams=10)
    a = analyze_week(storage, TEST_LEAGUE, 1)
    t = a["matchups"][0]["teams"][0]
    assert t["co_managed"] and len(t["display_names"]) == 2


def test_history_and_streaks_from_played_weeks(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    # weeks 1-3 played: roster 1 beats roster 2 every time
    for wk in range(1, 4):
        populate_matchups(storage, week=wk, teams=10,
                          scores={rid: (150 - rid) if rid != 2 else 80 for rid in range(1, 11)})
    populate_matchups(storage, week=4, teams=10)  # upcoming
    set_records(storage, records={1: (3, 0, 447.0), 2: (0, 3, 240.0)})
    a = analyze_week(storage, TEST_LEAGUE, 4)
    m = a["matchups"][0]
    assert m["h2h"]["record"] == {1: 3, 2: 0}
    assert m["h2h"]["last_meeting"]["week"] == 3
    t1 = m["teams"][0]
    assert t1["streak"] == "W3"
    assert t1["all_play"]["wins"] == 27  # beat all 9 others, 3 weeks running
    assert t1["record"]["wins"] == 3
    assert a["weeks_played"] == 3


def test_no_history_states_absence(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10)
    a = analyze_week(storage, TEST_LEAGUE, 1)
    m = a["matchups"][0]
    assert m["h2h"]["meetings"] == [] and m["h2h"]["last_meeting"] is None


def test_optimal_points_greedy_with_flex():
    roster = ["QB", "RB", "WR", "FLEX", "BN", "BN"]
    players = [
        {"position": "QB", "points": 20.0},
        {"position": "RB", "points": 15.0},
        {"position": "RB", "points": 12.0},
        {"position": "WR", "points": 10.0},
        {"position": "TE", "points": 8.0},
    ]
    # QB20 + RB15 + WR10 + best flex remaining (RB12) = 57
    assert optimal_points(roster, players) == 57.0
    assert optimal_points(roster, []) is None


def test_every_matchup_has_evidence(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10)
    a = analyze_week(storage, TEST_LEAGUE, 1)
    prefixes = ("sleeper:", "adp:", "computed:", "archive:", "editorial:", "take:")
    for m in a["matchups"]:
        assert m["evidence"]
        assert all(e.startswith(prefixes) for e in m["evidence"])


# ------------------------------------------------- a week that is half played

def _full(teams=10, base=100.0):
    return {rid: base + rid for rid in range(1, teams + 1)}


def test_a_thursday_night_score_is_not_a_finished_week(storage):
    """Six of twelve teams on 0.00 is Sunday morning, not a final table.

    The old predicate counted a week as played the moment ANY roster had
    points, so the front page called a 39.82 to 0.00 fragment a final
    score and the standings crowned a leader on half a slate."""
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores=_full())
    populate_matchups(storage, week=2, teams=10, scores={1: 39.82, 2: 14.2})
    states = week_states(storage, TEST_LEAGUE.league_id, 3)
    assert states[1] == COMPLETE
    assert states[2] == IN_PROGRESS
    assert states[3] == UNPLAYED
    scores = weekly_scores(storage, TEST_LEAGUE.league_id, 3)
    assert max(len(v) for v in scores.values()) == 1, "week 2 is not in the record"


def test_the_half_played_week_is_available_when_asked_for(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores=_full())
    populate_matchups(storage, week=2, teams=10, scores={1: 39.82, 2: 14.2})
    scores = weekly_scores(storage, TEST_LEAGUE.league_id, 3, include_in_progress=True)
    assert max(len(v) for v in scores.values()) == 2


def test_a_week_everybody_played_is_complete(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores=_full())
    populate_matchups(storage, week=2, teams=10, scores=_full(base=90.0))
    states = week_states(storage, TEST_LEAGUE.league_id, 2)
    assert states == {1: COMPLETE, 2: COMPLETE}


def test_a_stalled_early_week_is_closed_by_a_later_one(storage):
    """A team on a bye, or a week Sleeper never finished writing, must not
    leave the site permanently reporting an in-progress week 1 in December."""
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores={1: 101.0, 2: 98.0})
    populate_matchups(storage, week=2, teams=10, scores=_full())
    states = week_states(storage, TEST_LEAGUE.league_id, 2)
    assert states[1] == COMPLETE, "an older half-week is over, whatever it looks like"
    assert states[2] == COMPLETE


def test_a_week_nobody_has_played_is_unplayed(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10)
    assert week_states(storage, TEST_LEAGUE.league_id, 1) == {1: UNPLAYED}


# ------------------------------------- the table agrees with its own caption

def test_the_record_comes_from_the_games_not_from_sleepers_counter(storage):
    """Sleeper advances wins on its own schedule. Live on Disco this week:
    five rosters carried 2-0 while settings.fpts still held week 1 alone, so
    the front page printed "The Dude Abides 2-0 · 169.2" under a caption
    reading "after week 1"."""
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores=_full())
    populate_matchups(storage, week=2, teams=10, scores={1: 39.82, 2: 14.2})
    # Sleeper says everybody is 2-0; only week 1 has actually finished.
    set_records(storage, records={rid: (2, 0, 999.0) for rid in range(1, 11)})

    got = derived_records(storage, TEST_LEAGUE.league_id, 3)
    played = sum(r["wins"] + r["losses"] + r["ties"] for r in got.values())
    assert played == 10, "one game each, from the one week that finished"
    assert all(r["wins"] + r["losses"] <= 1 for r in got.values())
    # points agree with the same week
    assert got[1]["fpts"] == 101.0


def test_a_tie_is_a_tie(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10,
                      scores={rid: 100.0 for rid in range(1, 11)})
    got = derived_records(storage, TEST_LEAGUE.league_id, 1)
    assert got[1] == {"wins": 0, "losses": 0, "ties": 1, "fpts": 100.0, "pa": 100.0}


def test_no_completed_week_means_no_record(storage):
    populate_league(storage, teams=10, rounds=3, picks="complete")
    populate_matchups(storage, week=1, teams=10, scores={1: 39.82, 2: 14.2})
    set_records(storage, records={rid: (1, 0, 999.0) for rid in range(1, 11)})
    assert derived_records(storage, TEST_LEAGUE.league_id, 2) == {}
